"""make an email unique regardless of case

Sign-in now accepts an email as well as a username, and looks the address up
case-insensitively — nobody types an address in the case it was stored in, and
`EmailStr` only lowercases the domain. `users_email_key` is exact-case, though, so
`Bob@x.com` and `bob@x.com` could both exist, and that lookup would be a coin toss
between two accounts. This index closes that.

Over the whole table, not `WHERE deleted_at IS NULL`, to match `users_email_key`
beside it: a deleted account keeps its address reserved, which is what lets a
restore never collide (see `src/auth/users/bin.py`). That constraint stays — it is
now redundant with this one, but dropping it buys nothing and would be one more
thing for `downgrade` to put back.

**Can refuse to run.** If two accounts' addresses already differ only by case the
index cannot be built. Rather than let `CREATE UNIQUE INDEX` fail with Postgres's
own message, which names one clashing value and none of the accounts, the upgrade
looks first and names every clash — deleted accounts included, since the index
covers them too. On Render that stops the deploy at `preDeployCommand` and the old
release keeps serving; change one of each pair's addresses, then deploy again.

Revision ID: d9b5179da2ec
Revises: b3e7d2a94c18
Create Date: 2026-12-25 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd9b5179da2ec'
down_revision: Union[str, Sequence[str], None] = 'b3e7d2a94c18'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    clashes = op.get_bind().execute(sa.text(
        "SELECT lower(email) AS address, "
        "       string_agg(username, ', ' ORDER BY username) AS usernames "
        "FROM users GROUP BY lower(email) HAVING count(*) > 1 "
        "ORDER BY 1"
    )).all()
    if clashes:
        listed = "; ".join(f"{row.address} ({row.usernames})" for row in clashes)
        # Plain ASCII on purpose: this is read in whatever console the deploy runs
        # in, and an em dash came out as mojibake in a Windows one.
        raise RuntimeError(
            "Cannot make emails unique regardless of case. These accounts share an "
            f"address that differs only by case: {listed}. Change one address in "
            "each group (deleted accounts count), then run the migration again."
        )

    op.create_index(
        'uq_users_email_lower',
        'users',
        [sa.text('lower(email)')],
        unique=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_users_email_lower', table_name='users')
