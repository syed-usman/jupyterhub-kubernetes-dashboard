"""``python -m jupyterhub_k8s_dashboard`` / ``jupyterhub-k8s-dashboard``."""

from __future__ import annotations

import argparse
import logging
import os


def main() -> None:
    parser = argparse.ArgumentParser(description="JupyterHub Kubernetes Dashboard")
    parser.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    parser.add_argument("--demo", action="store_true", help="serve a simulated deployment")
    parser.add_argument(
        "--dump-demo",
        metavar="DIR",
        help="write demo snapshot.json and history.json to DIR and exit",
    )
    args = parser.parse_args()
    if args.demo or args.dump_demo:
        os.environ["DEMO"] = "true"

    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    if args.dump_demo:
        from .demo import dump

        dump(args.dump_demo)
        return

    import uvicorn

    from .app import create_app

    uvicorn.run(
        create_app(),
        host=args.host,
        port=args.port,
        # X-Forwarded-* decide the logged client IP and whether cookies are marked
        # secure. Inside the cluster the NetworkPolicy only admits the hub's proxy, so
        # "*" is the practical default; narrow it with FORWARDED_ALLOW_IPS.
        proxy_headers=True,
        forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "*"),
        log_level="warning",
    )


if __name__ == "__main__":
    main()
