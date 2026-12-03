import math

from jupyterhub_k8s_dashboard.hub import _quantile, parse_hub_metrics

METRICS = """\
# TYPE jupyterhub_server_spawn_duration_seconds histogram
jupyterhub_server_spawn_duration_seconds_bucket{le="5.0",status="success"} 10
jupyterhub_server_spawn_duration_seconds_bucket{le="10.0",status="success"} 30
jupyterhub_server_spawn_duration_seconds_bucket{le="30.0",status="success"} 40
jupyterhub_server_spawn_duration_seconds_bucket{le="+Inf",status="success"} 40
jupyterhub_server_spawn_duration_seconds_count{status="success"} 40
jupyterhub_server_spawn_duration_seconds_sum{status="success"} 400
jupyterhub_server_spawn_duration_seconds_bucket{le="+Inf",status="failure"} 2
jupyterhub_server_spawn_duration_seconds_count{status="failure"} 2
jupyterhub_server_spawn_duration_seconds_sum{status="failure"} 600
# TYPE jupyterhub_total_users gauge
jupyterhub_total_users 12
# TYPE jupyterhub_running_servers gauge
jupyterhub_running_servers 4
# TYPE jupyterhub_active_users gauge
jupyterhub_active_users{period="24h"} 7
jupyterhub_active_users{period="7d"} 9
# TYPE jupyterhub_request_duration_seconds histogram
jupyterhub_request_duration_seconds_count{code="200",handler="a",method="GET"} 100
jupyterhub_request_duration_seconds_count{code="201",handler="b",method="POST"} 5
jupyterhub_request_duration_seconds_count{code="503",handler="a",method="GET"} 1
"""


def test_parse_hub_metrics():
    m = parse_hub_metrics(METRICS)
    assert m.total_users == 12
    assert m.running_servers == 4
    assert m.active_users == {"24h": 7, "7d": 9}
    assert m.requests_by_class == {"2xx": 105, "5xx": 1}
    assert m.spawn is not None
    assert m.spawn.success == 40
    assert m.spawn.failure == 2
    # Non-cumulative buckets
    assert [c for _, c in m.spawn.buckets] == [10, 20, 10, 0]
    # Median: rank 20 falls halfway through the 5-10s bucket
    assert m.spawn.p50 == 7.5


def test_quantile_edges():
    assert _quantile(0.5, []) is None
    assert _quantile(0.5, [(1.0, 0), (math.inf, 0)]) is None
    # Everything in the overflow bucket: report the highest finite bound
    assert _quantile(0.95, [(1.0, 0), (math.inf, 10)]) == 1.0


def test_no_spawn_metrics():
    assert (
        parse_hub_metrics("# TYPE jupyterhub_total_users gauge\njupyterhub_total_users 1\n").spawn
        is None
    )
