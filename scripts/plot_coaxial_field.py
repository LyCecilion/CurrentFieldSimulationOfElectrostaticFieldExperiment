from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

DEFAULT_INPUT = Path("output/black_points_by_angle.csv")
DEFAULT_FIELD_PLOT = Path("output/coaxial_field_plot.png")
DEFAULT_LOG_PLOT = Path("output/coaxial_log_radius_plot.png")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Plot coaxial cable electrostatic-field measurements from a pivoted radius CSV."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--field-output", type=Path, default=DEFAULT_FIELD_PLOT)
    parser.add_argument("--log-output", type=Path, default=DEFAULT_LOG_PLOT)
    parser.add_argument(
        "--angle-convention",
        choices=("math", "chart"),
        default="math",
        help="math: 0 deg points to +x like MATLAB polar; chart: 0 deg is downward as in the raw chart.",
    )
    parser.add_argument("--inner-radius-cm", type=float, default=1.0)
    parser.add_argument("--outer-radius-cm", type=float, default=6.5)
    parser.add_argument("--axis-limit-cm", type=float, default=6.5)
    parser.add_argument(
        "--field-line-angles-deg",
        default="0,45,90,135,180,225,270,315",
        help="Comma-separated field-line angles in degrees.",
    )
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args()


def configure_matplotlib() -> None:
    plt.rcParams["font.sans-serif"] = [
        "Source Han Serif SC",
        "Source Han Serif",
        "Microsoft YaHei",
        "SimHei",
        "Noto Sans CJK SC",
        "Arial Unicode MS",
        "DejaVu Sans",
    ]
    plt.rcParams["mathtext.fontset"] = "cm"
    plt.rcParams["axes.unicode_minus"] = False


def parse_angle_column(column_name: str) -> float | None:
    if not column_name.startswith("angle_"):
        return None
    raw_angle = column_name.removeprefix("angle_")
    try:
        return float(raw_angle)
    except ValueError:
        return None


def parse_angle_list(raw_angles: str) -> list[float]:
    angles: list[float] = []
    for raw_angle in raw_angles.split(","):
        stripped = raw_angle.strip()
        if stripped:
            angles.append(float(stripped) % 360.0)
    if not angles:
        raise ValueError("At least one field-line angle is required.")
    return angles


def read_pivoted_radii(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with path.open(newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")

        angle_columns = [
            (column, angle)
            for column in reader.fieldnames
            if (angle := parse_angle_column(column)) is not None
        ]
        angle_columns.sort(key=lambda item: item[1] % 360.0)
        if not angle_columns:
            raise ValueError(f"No angle_* columns found in {path}")

        rows: list[list[float]] = []
        for row in reader:
            values: list[float] = []
            for column, _ in angle_columns:
                cell = row.get(column, "").strip()
                if not cell:
                    raise ValueError(f"Missing radius value in column {column}")
                values.append(float(cell))
            rows.append(values)

    if not rows:
        raise ValueError(f"No data rows found in {path}")

    angles_deg = np.array([angle for _, angle in angle_columns], dtype=float)
    radii_cm = np.array(rows, dtype=float)
    return angles_deg, radii_cm


def angles_to_cartesian_radians(
    angles_deg: np.ndarray, angle_convention: str
) -> np.ndarray:
    if angle_convention == "chart":
        return np.deg2rad(angles_deg - 90.0)
    return np.deg2rad(angles_deg)


def order_outer_to_inner(radii_cm: np.ndarray) -> np.ndarray:
    mean_radii = np.mean(radii_cm, axis=1)
    if mean_radii[0] < mean_radii[-1]:
        return radii_cm[::-1]
    return radii_cm


def pol2cart(
    theta_rad: np.ndarray, radius: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    return radius * np.cos(theta_rad), radius * np.sin(theta_rad)


def draw_axis_arrow(
    ax: plt.Axes,
    start: tuple[float, float],
    delta: tuple[float, float],
    color: str = "black",
) -> None:
    ax.quiver(
        start[0],
        start[1],
        delta[0],
        delta[1],
        angles="xy",
        scale_units="xy",
        scale=1,
        color=color,
        linestyle="-.",
        linewidth=1.0,
        width=0.003,
    )


def plot_field(
    angles_deg: np.ndarray,
    radii_cm: np.ndarray,
    output_path: Path,
    angle_convention: str,
    inner_radius_cm: float,
    outer_radius_cm: float,
    axis_limit_cm: float,
    field_line_angles_deg: list[float],
    dpi: int,
) -> None:
    radii_for_levels = order_outer_to_inner(radii_cm)
    theta_rad = angles_to_cartesian_radians(angles_deg, angle_convention)
    mean_radii = np.mean(radii_for_levels, axis=1)

    fig, ax = plt.subplots(figsize=(4.8, 4.8), dpi=dpi)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    markers = ["o", "s", "v", "^", "*", "+", "p", "D", "x", "h"]
    colors = plt.rcParams["axes.prop_cycle"].by_key()["color"]
    for level_index, radius_row in enumerate(radii_for_levels):
        x_values, y_values = pol2cart(theta_rad, radius_row)
        ax.plot(
            x_values,
            y_values,
            linestyle="none",
            marker=markers[level_index % len(markers)],
            markersize=4.2,
            markerfacecolor="none",
            markeredgewidth=0.9,
            color=colors[level_index % len(colors)],
        )

    circle_theta = np.linspace(0.0, 2.0 * math.pi, 400)
    for radius in mean_radii:
        x_circle, y_circle = pol2cart(circle_theta, np.full_like(circle_theta, radius))
        ax.plot(x_circle, y_circle, color="black", linewidth=0.8)

    axis_arrow_length = axis_limit_cm * 2.23
    draw_axis_arrow(ax, (-axis_limit_cm, 0.0), (axis_arrow_length, 0.0), "black")
    draw_axis_arrow(ax, (0.0, -axis_limit_cm), (0.0, axis_arrow_length), "black")

    for field_line_angle_deg in field_line_angles_deg:
        ray_rad = math.radians(field_line_angle_deg)
        end = (
            outer_radius_cm * math.cos(ray_rad),
            outer_radius_cm * math.sin(ray_rad),
        )
        ax.annotate(
            "",
            xy=end,
            xytext=(0.0, 0.0),
            arrowprops={
                "arrowstyle": "->",
                "color": "red",
                "linewidth": 1.0,
                "alpha": 0.9,
                "shrinkA": 0,
                "shrinkB": 0,
            },
            zorder=4,
        )

    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(-axis_limit_cm - 0.35, axis_limit_cm + 0.35)
    ax.set_ylim(-axis_limit_cm - 0.35, axis_limit_cm + 0.35)
    ax.set_xlabel("x/cm")
    ax.set_ylabel("y/cm")
    ax.set_title("同轴电缆静电场描绘")
    ax.grid(True, color="#d9d9d9", linewidth=0.8)
    ax.tick_params(colors="black", labelcolor="black")
    ax.xaxis.label.set_color("black")
    ax.yaxis.label.set_color("black")
    ax.title.set_color("black")
    for spine in ax.spines.values():
        spine.set_color("black")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def plot_log_radius(
    radii_cm: np.ndarray,
    output_path: Path,
    inner_radius_cm: float,
    outer_radius_cm: float,
    dpi: int,
) -> None:
    radii_for_levels = order_outer_to_inner(radii_cm)
    measured_radius = np.mean(radii_for_levels, axis=1)
    relative_potential = np.linspace(0.1, 0.7, len(measured_radius))
    measured_log = np.log(measured_radius)

    theoretical_log = np.log(outer_radius_cm) - relative_potential * math.log(
        outer_radius_cm / inner_radius_cm
    )

    k, b = np.polyfit(relative_potential, measured_log, 1)
    fitted_log = k * relative_potential + b

    fig, ax = plt.subplots(figsize=(5.6, 4.0), dpi=dpi)
    ax.plot(relative_potential, measured_log, "b-o", label="实测结果")
    ax.plot(relative_potential, theoretical_log, "r-", label="理论结果")
    ax.plot(relative_potential, fitted_log, "g--", label="实测拟合")
    ax.set_xlabel("相对电位")
    ax.set_ylabel("半径对数")
    ax.set_title("同轴电缆模型测量结果与理论值的对比")
    ax.legend()
    ax.grid(True, color="#d9d9d9")

    sign = "+" if b >= 0 else "-"
    equation = f"$y = {k:.4f}\\,x {sign}\\,{abs(b):.4f}$"
    mid_x = (relative_potential[0] + relative_potential[-1]) / 2
    mid_y = k * mid_x + b
    ax.annotate(
        equation,
        (mid_x, mid_y),
        textcoords="offset points",
        xytext=(28, -14),
        fontsize=10,
        color="green",
        bbox={"fc": "white", "ec": "none", "alpha": 0.7, "pad": 2},
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    args = parse_args()
    configure_matplotlib()
    angles_deg, radii_cm = read_pivoted_radii(args.input)
    field_line_angles_deg = parse_angle_list(args.field_line_angles_deg)

    plot_field(
        angles_deg,
        radii_cm,
        args.field_output,
        args.angle_convention,
        args.inner_radius_cm,
        args.outer_radius_cm,
        args.axis_limit_cm,
        field_line_angles_deg,
        args.dpi,
    )
    plot_log_radius(
        radii_cm,
        args.log_output,
        args.inner_radius_cm,
        args.outer_radius_cm,
        args.dpi,
    )

    if not args.quiet:
        print(f"input: {args.input}")
        print(
            f"angles: {', '.join(str(int(angle)) if angle.is_integer() else str(angle) for angle in angles_deg)}"
        )
        print(f"radius_levels: {radii_cm.shape[0]}")
        print(
            f"field_lines: {', '.join(f'{angle:g}' for angle in field_line_angles_deg)}"
        )
        print(f"field_plot: {args.field_output}")
        print(f"log_plot: {args.log_output}")


if __name__ == "__main__":
    main()
