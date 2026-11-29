import math
from pathlib import Path

import httpx
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from globe_ui import api_client
from globe_ui.figures import EARTH_RADIUS_KM, THEMES, globe_figure, to_xyz, unique_pads

APP = str(Path(__file__).parents[1] / "src" / "globe_ui" / "app.py")


def make_launch(
    launch_id="a", net="2999-01-01T00:00:00Z", pad_id=1, orbit="Low Earth Orbit", supported=True
):
    return {
        "trajectory_supported": supported,
        "id": launch_id,
        "name": f"Rocket | Mission {launch_id}",
        "net": net,
        "status": "Go",
        "provider": "NASA",
        "rocket": "SLS Block 1",
        "mission_name": f"Mission {launch_id}",
        "mission_type": "Earth Science",
        "mission_description": "A test mission.",
        "orbit_name": orbit,
        "orbit_abbrev": "LEO",
        "pad": {
            "id": pad_id,
            "name": f"Pad {pad_id}",
            "location_name": "Kennedy Space Center, FL, USA",
            "country_code": "USA",
            "latitude": 28.6,
            "longitude": -80.6,
        },
    }


def make_trajectory(launch_id="a"):
    point = {"time": "2999-01-01T00:09:00Z", "lat": 28.0, "lon": -62.0, "alt_km": 500.0}
    return {
        "launch_id": launch_id,
        "orbit": {
            "perigee_km": 500.0,
            "apogee_km": 500.0,
            "inclination_deg": 28.6,
            "azimuth_deg": 90.0,
            "period_min": 94.6,
            "line1": "1 99999U",
            "line2": "2 99999",
        },
        "note": "Assumed orbit for Low Earth Orbit.",
        "ascent": [point, point],
        "track": [point, point, point],
    }


NO_TRAJECTORY = {
    "launch_id": "a",
    "orbit": None,
    "note": "No trajectory: the target orbit is Suborbital.",
    "ascent": [],
    "track": [],
}


def trace_names(figure):
    """The named series; the globe itself (sphere, grid, coastlines) is unnamed."""
    return [trace.name for trace in figure.data if trace.name]


def named(figure, name):
    return next(trace for trace in figure.data if trace.name == name)


def radius(trace, index=0):
    return math.hypot(trace.x[index], trace.y[index], trace.z[index])


# --- figures ---------------------------------------------------------------


def test_unique_pads_lists_each_pad_once():
    launches = [make_launch("a", pad_id=1), make_launch("b", pad_id=1), make_launch("c", pad_id=2)]

    assert [pad["id"] for pad in unique_pads(launches)] == [1, 2]


def test_globe_with_nothing_selected_shows_only_the_pads():
    figure = globe_figure([make_launch("a", pad_id=1), make_launch("b", pad_id=2)])

    assert trace_names(figure) == ["Other launch pads"]
    assert len(named(figure, "Other launch pads").x) == 2
    assert figure.data[0].type == "surface"  # the Earth
    assert figure.layout.scene.aspectmode == "cube"


def test_each_pad_marker_carries_its_own_name():
    here = make_launch("a", pad_id=1)
    there = make_launch("b", pad_id=2)
    there["pad"] |= {"latitude": 40.96, "longitude": 100.29}
    far = make_launch("c", pad_id=3)
    far["pad"] |= {"latitude": -5.2, "longitude": -52.8}

    pads = named(globe_figure([here, there, far]), "Other launch pads")

    assert len(pads.x) == len(pads.customdata) == 3
    for index, launch in enumerate([here, there, far]):
        pad = launch["pad"]
        assert pads.customdata[index][0] == pad["name"]
        assert (pads.x[index], pads.y[index], pads.z[index]) == pytest.approx(
            to_xyz(pad["latitude"], pad["longitude"], 45.0)
        )


def test_to_xyz_places_points_by_latitude_longitude_and_altitude():
    assert to_xyz(0, 0) == pytest.approx((EARTH_RADIUS_KM, 0, 0))
    assert to_xyz(0, 90) == pytest.approx((0, EARTH_RADIUS_KM, 0), abs=1e-6)
    assert to_xyz(90, 0, 500) == pytest.approx((0, 0, EARTH_RADIUS_KM + 500), abs=1e-6)


def test_globe_draws_the_selected_launch_and_looks_at_its_pad():
    launches = [make_launch("a", pad_id=1), make_launch("b", pad_id=2)]

    figure = globe_figure(launches, launches[0], make_trajectory(), theme="dark")

    assert trace_names(figure) == ["Other launch pads", "Orbit", "Ascent", "Launch pad"]
    # The selected pad is not also drawn as "other".
    assert len(named(figure, "Other launch pads").x) == 1
    assert len(named(figure, "Orbit").x) == 3
    assert named(figure, "Launch pad").customdata[0][0] == "Pad 1"
    assert named(figure, "Orbit").line.color == THEMES["dark"].orbit
    # The camera is on the pad's side of the Earth.
    eye = figure.layout.scene.camera.eye
    pad = to_xyz(28.6, -80.6)
    assert eye.x * pad[0] + eye.y * pad[1] + eye.z * pad[2] > 0


def test_globe_draws_the_orbit_at_its_altitude():
    launch = make_launch()

    figure = globe_figure([launch], launch, make_trajectory())

    assert radius(named(figure, "Orbit")) == pytest.approx(EARTH_RADIUS_KM + 500)
    assert radius(named(figure, "Launch pad")) < EARTH_RADIUS_KM + 100


def test_exaggeration_lifts_the_orbit_but_not_the_altitude_shown_on_hover():
    launch = make_launch()

    figure = globe_figure([launch], launch, make_trajectory(), exaggeration=4)

    orbit = named(figure, "Orbit")
    assert radius(orbit) == pytest.approx(EARTH_RADIUS_KM + 2000)
    assert orbit.customdata[0][1] == 500
    # The scene grows to hold the lifted orbit.
    assert figure.layout.scene.xaxis.range[1] > EARTH_RADIUS_KM + 2000


def test_globe_without_a_trajectory_still_marks_the_pad():
    launch = make_launch()

    figure = globe_figure([launch], launch, NO_TRAJECTORY)

    assert trace_names(figure) == ["Other launch pads", "Launch pad"]


def test_series_colours_differ_within_each_theme():
    for theme in THEMES.values():
        assert len({theme.orbit, theme.ascent, theme.pad, theme.muted}) == 4


# --- api client --------------------------------------------------------------


def test_client_requests_launches_and_trajectories():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/launches":
            return httpx.Response(200, json=[make_launch()])
        return httpx.Response(200, json=make_trajectory())

    def client():
        return httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))

    assert api_client.list_launches(client())[0]["id"] == "a"
    assert api_client.get_trajectory("a", 2, client())["launch_id"] == "a"
    assert seen == ["http://api/launches?limit=500", "http://api/launches/a/trajectory?orbits=2"]


def test_client_raises_on_an_error_response():
    client = httpx.Client(
        base_url="http://api", transport=httpx.MockTransport(lambda request: httpx.Response(500))
    )

    with pytest.raises(httpx.HTTPStatusError):
        api_client.list_launches(client)


# --- the app -----------------------------------------------------------------


@pytest.fixture
def run_app(monkeypatch):
    """Run the Streamlit script against a stubbed API client."""

    def run(launches, trajectory=None):
        def list_launches():
            if isinstance(launches, Exception):
                raise launches
            return launches

        st.cache_data.clear()
        monkeypatch.setattr(api_client, "list_launches", list_launches)
        monkeypatch.setattr(api_client, "get_trajectory", lambda launch_id, orbits: trajectory)
        return AppTest.from_file(APP, default_timeout=30).run()

    return run


def test_app_shows_the_next_launch_with_its_orbit(run_app):
    past = make_launch("old", net="2000-01-01T00:00:00Z")
    upcoming = make_launch("new", net="2999-01-01T00:00:00Z")

    app = run_app([past, upcoming], make_trajectory("new"))

    assert not app.exception
    assert app.sidebar.selectbox[0].value == upcoming
    assert app.subheader[0].value == "Rocket | Mission new"
    assert [metric.label for metric in app.metric] == [
        "Perigee",
        "Apogee",
        "Inclination",
        "Period",
        "Launch heading",
    ]
    assert app.metric[0].value == "500 km"
    assert any("Assumed orbit" in caption.value for caption in app.caption)
    assert any("drawn to scale" in caption.value for caption in app.caption)
    assert app.code[0].value == "1 99999U\n2 99999"


def test_app_says_when_altitudes_are_exaggerated(run_app):
    app = run_app([make_launch()], make_trajectory())

    app.sidebar.slider[1].set_value(5).run()

    assert not app.exception
    assert any("5 times their true height" in caption.value for caption in app.caption)


def test_app_opens_on_the_next_launch_whose_orbit_can_be_drawn(run_app):
    sooner = make_launch("sooner", net="2998-01-01T00:00:00Z", orbit="Unknown", supported=False)
    later = make_launch("later", net="2999-01-01T00:00:00Z")

    app = run_app([sooner, later], make_trajectory("later"))

    assert app.sidebar.selectbox[0].value == later


def test_app_explains_a_launch_with_no_trajectory(run_app):
    app = run_app([make_launch(orbit="Suborbital", supported=False)], NO_TRAJECTORY)

    assert not app.exception
    assert len(app.metric) == 0
    assert app.info[0].value == "No trajectory: the target orbit is Suborbital."


def test_app_reports_an_unreachable_api(run_app):
    app = run_app(httpx.ConnectError("connection refused"))

    assert not app.exception
    assert "Could not reach the API" in app.error[0].value


def test_app_reports_an_empty_database(run_app):
    app = run_app([])

    assert not app.exception
    assert "no launches" in app.warning[0].value
