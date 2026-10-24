"""Run the mock Starlink cloud: ``python -m devtools.starlink_mock``."""
from __future__ import annotations

import argparse
import logging

from .cloud import SCENARIOS
from .server import CloudServer


def main() -> None:
    """Parse the arguments and serve until interrupted."""
    parser = argparse.ArgumentParser(description="Local stand-in for the Starlink cloud")
    parser.add_argument("--host", default="127.0.0.1", help="interface to bind")
    parser.add_argument("--port", type=int, default=8787, help="port to bind (default 8787)")
    parser.add_argument(
        "--scenario", default="healthy", choices=SCENARIOS, help="starting scenario"
    )
    parser.add_argument("--verbose", action="store_true", help="log every request")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    server = CloudServer((args.host, args.port))
    server.cloud.apply_scenario(args.scenario)
    print(f"Mock Starlink cloud listening on {server.base_url}")
    print(f"Scenarios: {', '.join(SCENARIOS)}")
    print("Point the integration at it with:")
    print(f"  export STARLINK_REMOTE_DEV_BASE_URL={server.base_url}")
    print("Control API: /__scenario, /__mutate, /__requests, /__health")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
