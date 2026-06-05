from __future__ import annotations

import argparse
import csv
import math
from collections import Counter
from pathlib import Path

DEFAULT_INPUT = Path("output/black_points.csv")
DEFAULT_OUTPUT = Path("output/black_points_by_angle.csv")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Pivot extracted black point measurements into one column per angle."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--angle-column", default="angle_deg")
    parser.add_argument("--snapped-angle-column", default="angle_deg_snapped")
    parser.add_argument("--value-column", default="radius_cm_snapped")
    parser.add_argument("--sort-column", default="radius_cm_snapped")
    parser.add_argument(
        "--cluster-gap-deg",
        type=float,
        default=10.0,
        help="Adjacent points with true-angle gaps at or below this threshold are treated as one ray.",
    )
    parser.add_argument("--expected-values-per-angle", type=int, default=7)
    parser.add_argument("--quiet", action="store_true")
    return parser.parse_args()


def circular_angle_gap(left: float, right: float) -> float:
    return (right - left) % 360.0


def split_angle_clusters(
    rows: list[dict[str, str]], angle_column: str, cluster_gap_deg: float
) -> list[list[dict[str, str]]]:
    sorted_rows = sorted(rows, key=lambda row: float(row[angle_column]) % 360.0)
    if not sorted_rows:
        return []

    clusters: list[list[dict[str, str]]] = [[sorted_rows[0]]]
    for row in sorted_rows[1:]:
        previous_angle = float(clusters[-1][-1][angle_column]) % 360.0
        current_angle = float(row[angle_column]) % 360.0
        if circular_angle_gap(previous_angle, current_angle) <= cluster_gap_deg:
            clusters[-1].append(row)
        else:
            clusters.append([row])

    if len(clusters) > 1:
        first_angle = float(clusters[0][0][angle_column]) % 360.0
        last_angle = float(clusters[-1][-1][angle_column]) % 360.0
        if circular_angle_gap(last_angle, first_angle) <= cluster_gap_deg:
            clusters[0] = clusters[-1] + clusters[0]
            clusters.pop()

    return clusters


def representative_snapped_angle(
    cluster: list[dict[str, str]], snapped_angle_column: str
) -> float:
    counts = Counter(row[snapped_angle_column] for row in cluster)
    most_common_count = counts.most_common(1)[0][1]
    candidates = [
        float(angle) for angle, count in counts.items() if count == most_common_count
    ]
    return min(candidates, key=lambda angle: angle % 360.0)


def format_angle(angle: float) -> str:
    if abs(angle - round(angle)) < 1e-9:
        return str(int(round(angle)) % 360)
    return f"{angle:.1f}".rstrip("0").rstrip(".")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as csv_file:
        return list(csv.DictReader(csv_file))


def write_pivot(
    path: Path,
    clusters: list[list[dict[str, str]]],
    snapped_angle_column: str,
    value_column: str,
    sort_column: str,
) -> list[str]:
    columns: list[tuple[float, str, list[str]]] = []
    for cluster in clusters:
        angle = representative_snapped_angle(cluster, snapped_angle_column)
        sorted_cluster = sorted(cluster, key=lambda row: float(row[sort_column]))
        values = [row[value_column] for row in sorted_cluster]
        columns.append((angle % 360.0, f"angle_{format_angle(angle)}", values))

    columns.sort(key=lambda item: item[0])
    max_length = max((len(values) for _, _, values in columns), default=0)

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow([name for _, name, _ in columns] + ["average", "ln_average"])
        for row_index in range(max_length):
            row_values = [
                values[row_index] if row_index < len(values) else ""
                for _, _, values in columns
            ]
            numeric = [float(v) for v in row_values if v != ""]
            average = sum(numeric) / len(numeric) if numeric else None
            avg = f"{average:.2f}" if average is not None else ""
            ln_avg = (
                f"{math.log(average):.2f}"
                if average is not None and average > 0
                else ""
            )
            writer.writerow(row_values + [avg, ln_avg])

    return [name for _, name, _ in columns]


def main() -> None:
    args = parse_args()
    rows = read_rows(args.input)
    clusters = split_angle_clusters(rows, args.angle_column, args.cluster_gap_deg)
    columns = write_pivot(
        args.output,
        clusters,
        args.snapped_angle_column,
        args.value_column,
        args.sort_column,
    )

    short_clusters = [
        (
            format_angle(
                representative_snapped_angle(cluster, args.snapped_angle_column)
            ),
            len(cluster),
        )
        for cluster in clusters
        if len(cluster) != args.expected_values_per_angle
    ]

    if not args.quiet:
        print(f"input: {args.input}")
        print(f"output: {args.output}")
        print(f"columns: {len(columns)}")
        print(f"rows_per_column_expected: {args.expected_values_per_angle}")
        if short_clusters:
            print(
                f"warning: non-{args.expected_values_per_angle}-value columns: {short_clusters}"
            )
        else:
            print("all columns have the expected value count")


if __name__ == "__main__":
    main()
