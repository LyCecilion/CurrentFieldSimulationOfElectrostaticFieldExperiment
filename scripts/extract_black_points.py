from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

DEFAULT_IMAGE = Path("example/RawDataOfCoaxialCableElectrostaticFieldExperiment.jpg")
DEFAULT_CSV = Path("output/black_points.csv")
DEFAULT_DEBUG_IMAGE = Path("output/black_points_debug.jpg")


@dataclass(frozen=True)
class Geometry:
    center_x: float
    center_y: float
    outer_radius_px: float
    inner_radius_px: float


@dataclass(frozen=True)
class PointMeasurement:
    index: int
    x_px: float
    y_px: float
    angle_deg: float
    angle_deg_snapped: float
    radius_px: float
    radius_cm: float
    radius_cm_snapped: float
    ring_2mm: int
    area_px: int
    bbox_x: int
    bbox_y: int
    bbox_w: int
    bbox_h: int


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract black dot angle/radius measurements from the coaxial cable polar chart."
    )
    parser.add_argument("--image", type=Path, default=DEFAULT_IMAGE)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--debug-image", type=Path, default=DEFAULT_DEBUG_IMAGE)
    parser.add_argument("--outer-radius-cm", type=float, default=6.5)
    parser.add_argument("--inner-radius-cm", type=float, default=1.0)
    parser.add_argument(
        "--allowed-angle-mode",
        choices=("experiment", "uniform"),
        default="experiment",
        help="experiment: snap to angles that are multiples of 30 or 45 degrees; uniform: use --angle-step-deg.",
    )
    parser.add_argument("--angle-step-deg", type=float, default=5.0)
    parser.add_argument("--radius-step-cm", type=float, default=0.2)
    parser.add_argument("--black-threshold", type=int, default=80)
    parser.add_argument("--red-saturation-threshold", type=int, default=80)
    parser.add_argument("--red-value-threshold", type=int, default=50)
    parser.add_argument("--min-area", type=int, default=15)
    parser.add_argument("--max-area", type=int, default=220)
    parser.add_argument("--open-kernel", type=int, default=7)
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args()


def snap(value: float, step: float) -> float:
    if step <= 0:
        return value
    return round(value / step) * step


def experiment_allowed_angles() -> list[float]:
    return sorted({float(angle) for step in (30, 45) for angle in range(0, 360, step)})


def circular_distance_deg(left: float, right: float) -> float:
    delta = abs((left - right) % 360.0)
    return min(delta, 360.0 - delta)


def snap_angle(
    angle_deg: float, allowed_angle_mode: str, angle_step_deg: float
) -> float:
    angle_deg %= 360.0
    if allowed_angle_mode == "uniform":
        return snap(angle_deg, angle_step_deg) % 360.0

    allowed_angles = experiment_allowed_angles()
    return (
        min(
            allowed_angles,
            key=lambda allowed: (circular_distance_deg(angle_deg, allowed), allowed),
        )
        % 360.0
    )


def detect_geometry(
    gray: np.ndarray, outer_radius_cm: float, inner_radius_cm: float
) -> Geometry:
    height, width = gray.shape
    min_side = min(height, width)
    blurred = cv2.medianBlur(gray, 5)

    circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=min_side // 4,
        param1=80,
        param2=40,
        minRadius=int(min_side * 0.30),
        maxRadius=int(min_side * 0.45),
    )
    if circles is None:
        raise RuntimeError("Could not detect the outer polar chart circle.")

    candidates: list[tuple[float, float, float]] = []
    for x, y, radius in np.asarray(circles[0], dtype=float):
        margin = 20
        fully_inside = (
            x - radius > margin
            and y - radius > margin
            and x + radius < width - margin
            and y + radius < height - margin
        )
        close_to_image_center = (
            abs(x - width / 2) < width * 0.18 and abs(y - height / 2) < height * 0.18
        )
        if fully_inside and close_to_image_center:
            candidates.append((x, y, radius))

    if not candidates:
        raise RuntimeError("Detected circles, but none matched the chart position.")

    center_x, center_y, hough_outer_radius_px = max(
        candidates, key=lambda item: item[2]
    )
    outer_radius_px = refine_outer_radius_from_radial_profile(
        gray, center_x, center_y, hough_outer_radius_px
    )
    inner_radius_px = outer_radius_px * inner_radius_cm / outer_radius_cm
    return Geometry(center_x, center_y, outer_radius_px, inner_radius_px)


def refine_outer_radius_from_radial_profile(
    gray: np.ndarray,
    center_x: float,
    center_y: float,
    initial_outer_radius_px: float,
) -> float:
    height, width = gray.shape
    y_coords, x_coords = np.indices((height, width))
    radius = np.hypot(x_coords - center_x, y_coords - center_y)
    dark = gray < 110

    search_min = max(50, int(initial_outer_radius_px - 90))
    search_max = min(int(min(height, width) * 0.45), int(initial_outer_radius_px + 90))
    radial_density: list[tuple[int, float]] = []
    for radius_px in range(search_min, search_max + 1):
        annulus = (radius >= radius_px) & (radius < radius_px + 1)
        if np.any(annulus):
            radial_density.append((radius_px, float(np.mean(dark[annulus]))))

    if len(radial_density) < 5:
        return initial_outer_radius_px

    values = np.array([density for _, density in radial_density], dtype=float)
    smoothed = np.convolve(values, np.ones(3) / 3, mode="same")
    max_density = float(np.max(smoothed))
    if max_density <= 0:
        return initial_outer_radius_px

    peaks: list[tuple[int, float]] = []
    for index in range(2, len(radial_density) - 2):
        radius_px = radial_density[index][0]
        density = float(smoothed[index])
        if (
            density >= smoothed[index - 1]
            and density >= smoothed[index + 1]
            and density > max_density * 0.60
        ):
            peaks.append((radius_px, density))

    if not peaks:
        return initial_outer_radius_px

    # Use the outermost strong circular-line peak. Hough often locks onto a nearby
    # inner grid circle when many concentric rings have similar contrast.
    return float(max(peaks, key=lambda item: item[0])[0])


def build_black_dot_mask(
    image_bgr: np.ndarray,
    geometry: Geometry,
    black_threshold: int,
    red_saturation_threshold: int,
    red_value_threshold: int,
    open_kernel: int,
) -> np.ndarray:
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)

    hue = hsv[:, :, 0]
    saturation = hsv[:, :, 1]
    value = hsv[:, :, 2]
    red_ink = (
        ((hue < 10) | (hue > 170))
        & (saturation > red_saturation_threshold)
        & (value > red_value_threshold)
    )
    dark_non_red = (gray < black_threshold) & ~red_ink

    height, width = gray.shape
    y_coords, x_coords = np.ogrid[:height, :width]
    distance = np.hypot(x_coords - geometry.center_x, y_coords - geometry.center_y)
    chart_annulus = (distance > geometry.inner_radius_px + 5) & (
        distance < geometry.outer_radius_px - 20
    )

    mask = np.zeros_like(gray, dtype=np.uint8)
    mask[dark_non_red & chart_annulus] = 255

    if open_kernel % 2 == 0:
        open_kernel += 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (open_kernel, open_kernel))
    return cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)


def extract_measurements(
    dot_mask: np.ndarray,
    geometry: Geometry,
    outer_radius_cm: float,
    allowed_angle_mode: str,
    angle_step_deg: float,
    radius_step_cm: float,
    min_area: int,
    max_area: int,
) -> list[PointMeasurement]:
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(dot_mask)
    _ = labels
    measurements: list[PointMeasurement] = []

    for component_id in range(1, count):
        bbox_x, bbox_y, bbox_w, bbox_h, area = (
            int(value) for value in stats[component_id]
        )
        x_px, y_px = (float(value) for value in centroids[component_id])

        if not (min_area <= area <= max_area):
            continue
        if not (4 <= bbox_w <= 25 and 4 <= bbox_h <= 25):
            continue

        aspect = bbox_w / bbox_h
        if not (0.55 <= aspect <= 1.85):
            continue

        dx = x_px - geometry.center_x
        dy = y_px - geometry.center_y
        radius_px = math.hypot(dx, dy)
        if not (
            geometry.inner_radius_px + 5 < radius_px < geometry.outer_radius_px - 20
        ):
            continue

        angle_deg = math.degrees(math.atan2(dx, dy)) % 360.0
        radius_cm = radius_px * outer_radius_cm / geometry.outer_radius_px
        radius_cm_snapped = round(radius_cm, 2)

        measurements.append(
            PointMeasurement(
                index=0,
                x_px=x_px,
                y_px=y_px,
                angle_deg=angle_deg,
                angle_deg_snapped=snap_angle(
                    angle_deg, allowed_angle_mode, angle_step_deg
                ),
                radius_px=radius_px,
                radius_cm=radius_cm,
                radius_cm_snapped=radius_cm_snapped,
                ring_2mm=int(round(radius_cm / radius_step_cm)),
                area_px=area,
                bbox_x=bbox_x,
                bbox_y=bbox_y,
                bbox_w=bbox_w,
                bbox_h=bbox_h,
            )
        )

    measurements.sort(
        key=lambda item: (
            item.angle_deg_snapped,
            item.radius_cm_snapped,
            item.angle_deg,
            item.radius_cm,
        )
    )
    return [
        PointMeasurement(
            index=i, **{k: v for k, v in measurement.__dict__.items() if k != "index"}
        )
        for i, measurement in enumerate(measurements, start=1)
    ]


def write_csv(
    path: Path, measurements: list[PointMeasurement], geometry: Geometry
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "index",
        "angle_deg",
        "angle_deg_snapped",
        "radius_cm",
        "radius_cm_snapped",
        "ring_2mm",
        "radius_px",
        "x_px",
        "y_px",
        "area_px",
        "bbox_x",
        "bbox_y",
        "bbox_w",
        "bbox_h",
        "chart_center_x_px",
        "chart_center_y_px",
        "chart_outer_radius_px",
        "chart_inner_radius_px",
    ]
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        for point in measurements:
            row = point.__dict__.copy()
            row.update(
                {
                    "angle_deg": f"{point.angle_deg:.3f}",
                    "angle_deg_snapped": f"{point.angle_deg_snapped:.1f}",
                    "radius_cm": f"{point.radius_cm:.4f}",
                    "radius_cm_snapped": f"{point.radius_cm_snapped:.2f}",
                    "radius_px": f"{point.radius_px:.3f}",
                    "x_px": f"{point.x_px:.3f}",
                    "y_px": f"{point.y_px:.3f}",
                    "chart_center_x_px": f"{geometry.center_x:.3f}",
                    "chart_center_y_px": f"{geometry.center_y:.3f}",
                    "chart_outer_radius_px": f"{geometry.outer_radius_px:.3f}",
                    "chart_inner_radius_px": f"{geometry.inner_radius_px:.3f}",
                }
            )
            writer.writerow(row)


def write_debug_image(
    path: Path,
    image_bgr: np.ndarray,
    measurements: list[PointMeasurement],
    geometry: Geometry,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    debug = image_bgr.copy()

    center = (int(round(geometry.center_x)), int(round(geometry.center_y)))
    cv2.circle(debug, center, int(round(geometry.outer_radius_px)), (0, 180, 255), 2)
    cv2.circle(debug, center, int(round(geometry.inner_radius_px)), (0, 180, 255), 2)
    cv2.drawMarker(
        debug,
        center,
        (0, 180, 255),
        markerType=cv2.MARKER_CROSS,
        markerSize=24,
        thickness=2,
    )

    for point in measurements:
        x = int(round(point.x_px))
        y = int(round(point.y_px))
        cv2.circle(debug, (x, y), 10, (0, 255, 0), 2)
        cv2.putText(
            debug,
            str(point.index),
            (x + 8, y - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 100, 255),
            1,
            cv2.LINE_AA,
        )

    if not cv2.imwrite(str(path), debug):
        raise RuntimeError(f"Could not write debug image: {path}")


def main() -> None:
    args = parse_args()
    image = cv2.imread(str(args.image))
    if image is None:
        raise FileNotFoundError(f"Could not read image: {args.image}")

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    geometry = detect_geometry(gray, args.outer_radius_cm, args.inner_radius_cm)
    dot_mask = build_black_dot_mask(
        image,
        geometry,
        args.black_threshold,
        args.red_saturation_threshold,
        args.red_value_threshold,
        args.open_kernel,
    )
    measurements = extract_measurements(
        dot_mask,
        geometry,
        args.outer_radius_cm,
        args.allowed_angle_mode,
        args.angle_step_deg,
        args.radius_step_cm,
        args.min_area,
        args.max_area,
    )

    write_csv(args.csv, measurements, geometry)
    write_debug_image(args.debug_image, image, measurements, geometry)

    if not args.quiet:
        print(f"image: {args.image}")
        print(
            "chart: "
            f"center=({geometry.center_x:.2f}, {geometry.center_y:.2f}), "
            f"outer_radius={geometry.outer_radius_px:.2f}px, "
            f"inner_radius={geometry.inner_radius_px:.2f}px"
        )
        print(f"points: {len(measurements)}")
        print(f"csv: {args.csv}")
        print(f"debug_image: {args.debug_image}")


if __name__ == "__main__":
    main()
