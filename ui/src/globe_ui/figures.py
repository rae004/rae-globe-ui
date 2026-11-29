"""The globe figure: a 3D Earth with the ascent and orbit drawn at altitude.

Everything is placed in kilometres from the centre of the Earth, so a point's
height above the globe is its real altitude times the exaggeration factor.

Colours are the first three slots of a categorical palette checked for
colour-blind separation in both themes: orbit, ascent, launch pad. The other
pads are context, so they are drawn in a neutral grey rather than a series
colour.
"""

import json
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import plotly.graph_objects as go

EARTH_RADIUS_KM = 6371.0

# Natural Earth 1:110m coastlines (public domain), unchanged from
# https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_coastline.geojson
COASTLINES_PATH = Path(__file__).parent / "data" / "ne_110m_coastline.geojson"

# Things drawn on the surface sit slightly above the sphere, so the sphere's
# flat facets do not cut through them.
_GRID_LIFT_KM = 12.0
_COAST_LIFT_KM = 18.0
_SHADOW_LIFT_KM = 24.0
_PAD_LIFT_KM = 45.0

# Distance of the camera from the centre, in units of the scene's width.
_CAMERA_DISTANCE = 1.3
_CAMERA_OFFSET_DEG = 20.0

Path3d = list[tuple[float, float, float]]


@dataclass(frozen=True)
class Theme:
    surface: str
    ocean: str
    border: str
    grid: str
    text: str
    muted: str
    orbit: str
    ascent: str
    pad: str


THEMES = {
    "light": Theme(
        surface="#ffffff",
        ocean="#f1f3f5",
        border="#9a9a9a",
        grid="#dcdcdc",
        text="#191919",
        muted="#8a8a8a",
        orbit="#257de0",
        ascent="#f47230",
        pad="#00b894",
    ),
    "dark": Theme(
        surface="#191919",
        ocean="#262626",
        border="#6e6e6e",
        grid="#3a3a3a",
        text="#efefef",
        muted="#9c9c9c",
        orbit="#338ced",
        ascent="#e76624",
        pad="#00a888",
    ),
}


def unique_pads(launches: list[dict]) -> list[dict]:
    """Each pad once, in the order first seen."""
    pads: dict[int, dict] = {}
    for launch in launches:
        pads.setdefault(launch["pad"]["id"], launch["pad"])
    return list(pads.values())


def to_xyz(lat: float, lon: float, alt_km: float = 0.0) -> tuple[float, float, float]:
    """Latitude, longitude and altitude to kilometres from the Earth's centre."""
    radius = EARTH_RADIUS_KM + alt_km
    lat_rad, lon_rad = math.radians(lat), math.radians(lon)
    return (
        radius * math.cos(lat_rad) * math.cos(lon_rad),
        radius * math.cos(lat_rad) * math.sin(lon_rad),
        radius * math.sin(lat_rad),
    )


def _columns(paths: list[Path3d]) -> dict[str, list[float | None]]:
    """Several paths as x, y and z columns, with a gap between each path."""
    columns: dict[str, list[float | None]] = {"x": [], "y": [], "z": []}
    for path in paths:
        if columns["x"]:
            for column in columns.values():
                column.append(None)
        for point in path:
            for column, value in zip(columns.values(), point, strict=True):
                column.append(value)
    return columns


@cache
def _coastlines() -> dict[str, list[float | None]]:
    features = json.loads(COASTLINES_PATH.read_text())["features"]
    return _columns(
        [
            [to_xyz(lat, lon, _COAST_LIFT_KM) for lon, lat in feature["geometry"]["coordinates"]]
            for feature in features
        ]
    )


@cache
def _graticule() -> dict[str, list[float | None]]:
    """Meridians and parallels every 30 degrees."""
    meridians = [
        [to_xyz(lat, lon, _GRID_LIFT_KM) for lat in range(-90, 91, 3)]
        for lon in range(-180, 180, 30)
    ]
    parallels = [
        [to_xyz(lat, lon, _GRID_LIFT_KM) for lon in range(-180, 181, 3)]
        for lat in range(-60, 61, 30)
    ]
    return _columns(meridians + parallels)


@cache
def _sphere() -> dict[str, list[list[float]]]:
    grid = [[to_xyz(lat, lon) for lon in range(-180, 181, 3)] for lat in range(-90, 91, 3)]
    return {
        axis: [[point[index] for point in row] for row in grid] for index, axis in enumerate("xyz")
    }


def _earth(colours: Theme) -> list[go.Surface | go.Scatter3d]:
    backdrop = {"hoverinfo": "skip", "showlegend": False, "mode": "lines"}
    return [
        go.Surface(
            **_sphere(),
            colorscale=[[0, colours.ocean], [1, colours.ocean]],
            showscale=False,
            hoverinfo="skip",
            # No outline rings drawn across the sphere under the pointer.
            contours={axis: {"highlight": False} for axis in "xyz"},
            # Mostly flat colour, with a little shading so it reads as a ball.
            lighting={"ambient": 0.9, "diffuse": 0.25, "specular": 0.0, "roughness": 1.0},
        ),
        go.Scatter3d(**_graticule(), line={"width": 1, "color": colours.grid}, **backdrop),
        go.Scatter3d(**_coastlines(), line={"width": 2, "color": colours.border}, **backdrop),
    ]


def _pads(pads: list[dict], name: str, size: float, colour: str, colours: Theme) -> go.Scatter3d:
    # No text labels: in a 3D scene the globe cuts through them. The name is in the hover text.
    return go.Scatter3d(
        name=name,
        # One run of points with no gaps, so each marker lines up with its customdata row.
        **_columns([[to_xyz(pad["latitude"], pad["longitude"], _PAD_LIFT_KM) for pad in pads]]),
        mode="markers",
        marker={"size": size, "color": colour, "line": {"width": 1, "color": colours.surface}},
        customdata=[[pad["name"], pad["location_name"] or ""] for pad in pads],
        hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<extra></extra>",
    )


def _path(points: list[dict], name: str, colour: str, exaggeration: float) -> go.Scatter3d:
    """A path drawn at altitude. The hover text gives the real altitude."""
    return go.Scatter3d(
        name=name,
        **_columns(
            [[to_xyz(p["lat"], p["lon"], p["alt_km"] * exaggeration) for p in points]],
        ),
        mode="lines",
        line={"width": 5, "color": colour},
        customdata=[
            [point["time"][:19].replace("T", " "), round(point["alt_km"])] for point in points
        ],
        hovertemplate=f"<b>{name}</b><br>%{{customdata[0]}} UTC<br>"
        "Altitude %{customdata[1]:,} km<extra></extra>",
    )


def _ground_track(points: list[dict], colour: str) -> go.Scatter3d:
    """The path's shadow on the surface, so its height above the globe can be judged."""
    return go.Scatter3d(
        **_columns([[to_xyz(p["lat"], p["lon"], _SHADOW_LIFT_KM) for p in points]]),
        mode="lines",
        line={"width": 2, "color": colour},
        opacity=0.35,
        hoverinfo="skip",
        showlegend=False,
    )


def globe_figure(
    launches: list[dict],
    selected: dict | None = None,
    trajectory: dict | None = None,
    theme: str = "light",
    exaggeration: float = 1.0,
) -> go.Figure:
    """A 3D globe with every pad, and the selected launch's pad, ascent and orbit.

    ``exaggeration`` multiplies the drawn altitude of the ascent and orbit;
    1 is true scale.
    """
    colours = THEMES[theme]
    selected_pad = selected["pad"] if selected else None
    others = [pad for pad in unique_pads(launches) if not selected_pad or pad != selected_pad]

    flown: list[dict] = []
    if trajectory and trajectory["track"]:
        flown = trajectory["ascent"] + trajectory["track"]

    # A cube that holds the globe and the highest point drawn, so the scale is
    # the same on every axis.
    highest = max((point["alt_km"] for point in flown), default=0.0) * exaggeration
    extent = (EARTH_RADIUS_KM + highest) * 1.03
    axis = {"visible": False, "range": [-extent, extent], "showspikes": False}
    # Markers are sized in pixels; shrink them as a high orbit shrinks the globe.
    marker_scale = max(0.6, (EARTH_RADIUS_KM / extent) ** 0.5)

    figure = go.Figure(_earth(colours))
    figure.add_trace(_pads(others, "Other launch pads", 4 * marker_scale, colours.muted, colours))
    if flown:
        figure.add_trace(_ground_track(flown, colours.orbit))
        figure.add_trace(_path(trajectory["track"], "Orbit", colours.orbit, exaggeration))
        figure.add_trace(_path(trajectory["ascent"], "Ascent", colours.ascent, exaggeration))
    if selected_pad:
        figure.add_trace(
            _pads([selected_pad], "Launch pad", 7 * marker_scale, colours.pad, colours)
        )

    # View the pad from the south-west rather than from straight above, so the
    # climb away from the surface is seen from the side.
    centre = selected_pad or {"latitude": 20.0, "longitude": -40.0}
    eye = to_xyz(
        max(-80.0, centre["latitude"] - _CAMERA_OFFSET_DEG),
        centre["longitude"] - _CAMERA_OFFSET_DEG,
    )
    figure.update_layout(
        height=680,
        margin={"l": 0, "r": 0, "t": 0, "b": 0},
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": colours.text},
        scene={
            "xaxis": axis,
            "yaxis": axis,
            "zaxis": axis,
            "aspectmode": "cube",
            "bgcolor": "rgba(0,0,0,0)",
            "dragmode": "orbit",
            # Look straight down at the pad, north up.
            "camera": {
                "eye": dict(
                    zip("xyz", (v / EARTH_RADIUS_KM * _CAMERA_DISTANCE for v in eye), strict=True)
                ),
                "up": {"x": 0, "y": 0, "z": 1},
            },
        },
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.0,
            "x": 0,
            "traceorder": "reversed",
        },
        hoverlabel={"bgcolor": colours.surface, "font": {"color": colours.text}},
        # Keep the viewer's rotation and zoom until another launch is picked.
        uirevision=selected["id"] if selected else "none",
    )
    return figure
