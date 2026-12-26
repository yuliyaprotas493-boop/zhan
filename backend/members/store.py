from .common import LeaseConflict, MemberError, NotEligible, SCHEMA_VERSION
from .database import DatabaseMixin
from .identity import IdentityMixin
from .facts import FactsMixin
from .control import ControlMixin
from .receipts import ReceiptsMixin
from .learning import LearningMixin
from .projection import ProjectionMixin


class MemberStore(DatabaseMixin, IdentityMixin, FactsMixin, ControlMixin, ReceiptsMixin, LearningMixin, ProjectionMixin):
    """SQLite-backed member registry; every operation uses a short transaction.

    `db_path` should live in the host's private data directory. The file is created
    with mode 0600 and symlink or permissive existing files are rejected.
    """
