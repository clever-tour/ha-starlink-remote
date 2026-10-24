"""A stand-in for the Starlink consumer cloud, for development and tests.

The integration talks to three surfaces: the portal pages, the account JSON
APIs and the device gRPC-Web endpoint. This package answers all three with
deterministic data, so the integration can be exercised without a Starlink
account, without a dish and without touching the real service.

Two consumers share the same :class:`~devtools.starlink_mock.cloud.Cloud`
object:

* ``python -m devtools.starlink_mock`` serves it over HTTP for a real Home
  Assistant instance (see DEVELOPMENT.md and ``docker-compose.dev.yml``).
* The test suite routes ``httpx`` traffic into :meth:`Cloud.dispatch`, so the
  tests and the manual dev server can never drift apart.
"""

from .cloud import SCENARIOS, Cloud, RequestRecord
from .grpc import dish_status, frame, unframe

__all__ = ["SCENARIOS", "Cloud", "RequestRecord", "dish_status", "frame", "unframe"]
