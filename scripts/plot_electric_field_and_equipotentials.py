from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.tri as mtri
import numpy as np

DEFAULT_INPUT = Path("example/electric_field_points.csv")
DEFAULT_OUTPUT = Path("output/electric_field_and_equipotentials.png")


@dataclass(frozen=True)
class MeasurementPoint:
    voltage: float
    point_index: int
    x: float
    y: float


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Plot equipotential lines and continuous electric field lines from point data."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--grid-size", type=int, default=240)
    parser.add_argument("--field-line-count", type=int, default=5)
    parser.add_argument("--stream-linewidth", type=float, default=0.9)
    parser.add_argument("--stream-arrowsize", type=float, default=0.8)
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


def read_points(path: Path) -> list[MeasurementPoint]:
    with path.open(newline="", encoding="utf-8") as csv_file:
        reader = csv.DictReader(csv_file)
        points = [
            MeasurementPoint(
                voltage=float(row["Voltage(V)"]),
                point_index=int(row["Point_Index"]),
                x=float(row["X_Coordinate"]),
                y=float(row["Y_Coordinate"]),
            )
            for row in reader
        ]
    if not points:
        raise ValueError(f"No points found in {path}")
    return points


def build_interpolated_field(
    points: list[MeasurementPoint], grid_size: int
) -> tuple[np.ndarray, np.ndarray, np.ma.MaskedArray]:
    x = np.array([point.x for point in points], dtype=float)
    y = np.array([point.y for point in points], dtype=float)
    voltage = np.array([point.voltage for point in points], dtype=float)

    triangulation = mtri.Triangulation(x, y)
    interpolator = mtri.LinearTriInterpolator(triangulation, voltage)

    x_margin = max((x.max() - x.min()) * 0.04, 0.4)
    y_margin = max((y.max() - y.min()) * 0.04, 0.4)
    grid_x, grid_y = np.meshgrid(
        np.linspace(x.min() - x_margin, x.max() + x_margin, grid_size),
        np.linspace(y.min() - y_margin, y.max() + y_margin, grid_size),
    )
    grid_voltage = interpolator(grid_x, grid_y)
    return grid_x, grid_y, grid_voltage


def electric_field_from_potential(
    grid_x: np.ndarray,
    grid_y: np.ndarray,
    grid_voltage: np.ma.MaskedArray,
) -> tuple[np.ndarray, np.ndarray]:
    voltage = grid_voltage.filled(np.nan)
    dx = float(grid_x[0, 1] - grid_x[0, 0])
    dy = float(grid_y[1, 0] - grid_y[0, 0])
    gradient_y, gradient_x = np.gradient(voltage, dy, dx)
    return -gradient_x, -gradient_y


def masked_stream_field(
    grid_voltage: np.ma.MaskedArray,
    field_x: np.ndarray,
    field_y: np.ndarray,
) -> tuple[np.ma.MaskedArray, np.ma.MaskedArray]:
    mask = (
        np.ma.getmaskarray(grid_voltage)
        | ~np.isfinite(field_x)
        | ~np.isfinite(field_y)
        | (np.hypot(field_x, field_y) == 0)
    )
    return np.ma.array(field_x, mask=mask), np.ma.array(field_y, mask=mask)


def field_line_start_points(
    grid_x: np.ndarray,
    grid_y: np.ndarray,
    stream_field_x: np.ma.MaskedArray,
    stream_field_y: np.ma.MaskedArray,
    count: int,
) -> np.ndarray:
    if count <= 0:
        raise ValueError("--field-line-count must be positive.")

    valid = (
        ~np.ma.getmaskarray(stream_field_x)
        & ~np.ma.getmaskarray(stream_field_y)
        & np.isfinite(stream_field_x.filled(np.nan))
        & np.isfinite(stream_field_y.filled(np.nan))
    )
    valid_rows, valid_cols = np.where(valid)
    if len(valid_rows) == 0:
        raise ValueError("No valid grid cells are available for field-line starts.")

    y_min = float(grid_y[valid_rows, valid_cols].min())
    y_max = float(grid_y[valid_rows, valid_cols].max())
    target_y_values = np.linspace(y_min, y_max, count + 2)[1:-1]

    start_points: list[tuple[float, float]] = []
    for target_y in target_y_values:
        row_index = int(np.argmin(np.abs(grid_y[:, 0] - target_y)))
        valid_cols_in_row = np.where(valid[row_index, :])[0]
        if len(valid_cols_in_row) == 0:
            nearest_valid_row = min(
                np.unique(valid_rows),
                key=lambda candidate_row: abs(
                    float(grid_y[candidate_row, 0]) - target_y
                ),
            )
            valid_cols_in_row = np.where(valid[nearest_valid_row, :])[0]
            row_index = int(nearest_valid_row)

        # The field points from high potential to low potential in this data, so
        # starting near the left valid boundary gives readable left-to-right lines.
        col_index = int(valid_cols_in_row[min(3, len(valid_cols_in_row) - 1)])
        start_points.append(
            (float(grid_x[row_index, col_index]), float(grid_y[row_index, col_index]))
        )

    return np.array(start_points, dtype=float)


def grouped_by_voltage(
    points: list[MeasurementPoint],
) -> dict[float, list[MeasurementPoint]]:
    groups: dict[float, list[MeasurementPoint]] = defaultdict(list)
    for point in points:
        groups[point.voltage].append(point)
    return dict(sorted(groups.items()))


def plot_measurement_points(
    ax: plt.Axes, points: list[MeasurementPoint], colormap: matplotlib.colors.Colormap
) -> None:
    groups = grouped_by_voltage(points)
    voltages = np.array(sorted(groups), dtype=float)
    norm = plt.Normalize(vmin=float(voltages.min()), vmax=float(voltages.max()))

    for voltage, voltage_points in groups.items():
        ordered = sorted(voltage_points, key=lambda point: (point.y, point.x))
        x_values = [point.x for point in ordered]
        y_values = [point.y for point in ordered]
        color = colormap(norm(voltage))
        ax.plot(x_values, y_values, color=color, linewidth=1.0, alpha=0.85)
        ax.scatter(
            x_values,
            y_values,
            s=16,
            color=color,
            edgecolor="#005f9e",
            linewidth=0.5,
            zorder=5,
        )


def plot_field(
    points: list[MeasurementPoint],
    output: Path,
    grid_size: int,
    field_line_count: int,
    stream_linewidth: float,
    stream_arrowsize: float,
    dpi: int,
) -> None:
    grid_x, grid_y, grid_voltage = build_interpolated_field(points, grid_size)
    field_x, field_y = electric_field_from_potential(grid_x, grid_y, grid_voltage)

    voltages = sorted({point.voltage for point in points})
    levels = np.array(voltages, dtype=float)
    cmap = plt.get_cmap("viridis")
    norm = plt.Normalize(vmin=float(levels.min()), vmax=float(levels.max()))

    fig, ax = plt.subplots(figsize=(6.4, 4.8), dpi=dpi)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")

    contour = ax.contour(
        grid_x,
        grid_y,
        grid_voltage,
        levels=levels,
        cmap=cmap,
        norm=norm,
        linewidths=1.2,
    )
    ax.clabel(contour, inline=True, fontsize=8, fmt=lambda value: f"{value:g} V")
    plot_measurement_points(ax, points, cmap)

    stream_field_x, stream_field_y = masked_stream_field(grid_voltage, field_x, field_y)
    start_points = field_line_start_points(
        grid_x,
        grid_y,
        stream_field_x,
        stream_field_y,
        field_line_count,
    )
    ax.streamplot(
        grid_x[0, :],
        grid_y[:, 0],
        stream_field_x,
        stream_field_y,
        start_points=start_points,
        integration_direction="forward",
        linewidth=stream_linewidth,
        color="#e4572e",
        arrowsize=stream_arrowsize,
        arrowstyle="->",
        minlength=0.08,
        zorder=4,
    )

    mappable = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    mappable.set_array([])
    colorbar = fig.colorbar(mappable, ax=ax, pad=0.03)
    colorbar.set_ticks(levels)
    colorbar.set_label("电势 / V")

    ax.set_title("电场线与等势线")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, color="#d9d9d9", linewidth=0.8)
    for spine in ax.spines.values():
        spine.set_color("black")

    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)


def main() -> None:
    args = parse_args()
    configure_matplotlib()
    points = read_points(args.input)
    plot_field(
        points,
        args.output,
        args.grid_size,
        args.field_line_count,
        args.stream_linewidth,
        args.stream_arrowsize,
        args.dpi,
    )
    if not args.quiet:
        print(f"input: {args.input}")
        print(f"points: {len(points)}")
        print(
            f"voltages: {', '.join(f'{voltage:g}' for voltage in sorted({point.voltage for point in points}))}"
        )
        print(f"output: {args.output}")


if __name__ == "__main__":
    main()
