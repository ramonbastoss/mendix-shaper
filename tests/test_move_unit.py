"""Re-parenting a unit, and deleting one that nothing is left inside.

Builds a throwaway `.mpr` in a temp directory, so no app is required. Run it
directly:

    python tests/test_move_unit.py

Prints one line per case and exits non-zero on failure, the same shape as
tests/test_storage.py — no test runner is a dependency of this repo yet.

The two cases that matter are the ones no later check catches. A containment
cycle detaches a whole subtree while leaving every row in place, and `mx check`
reads the tree it can reach, so it reports nothing. Deleting a container that
still holds documents is the same damage approached from the other side: the
rows survive with a `ContainerID` naming a unit that is gone.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import storage  # noqa: E402

ROOT = str(uuid.uuid4())
SOURCE = str(uuid.uuid4())
TARGET = str(uuid.uuid4())
NESTED = str(uuid.uuid4())
DOCUMENT = str(uuid.uuid4())

PASSED = FAILED = 0
WORKSPACE = None
MPR = None


def case(title, fn, expect_error):
    global PASSED, FAILED
    try:
        fn()
        raised, message = False, ""
    except Exception as exc:                   # noqa: BLE001 - that is the assertion
        raised, message = True, str(exc)
    if raised == expect_error:
        PASSED += 1
        print(f"[PASS] {title}")
    else:
        FAILED += 1
        print(f"[FAIL] {title}")
        print(f"       expected {'an error' if expect_error else 'no error'}, "
              f"got {'an error' if raised else 'none'}")
        if message:
            print(f"       {message[:200]}")


def check(title, got, want):
    global PASSED, FAILED
    if got == want:
        PASSED += 1
        print(f"[PASS] {title}")
    else:
        FAILED += 1
        print(f"[FAIL] {title}")
        print(f"       expected {want!r}, got {got!r}")


def fresh_model():
    """A temp app: a root, two folders, and one document inside the first."""
    global WORKSPACE, MPR
    if WORKSPACE:
        shutil.rmtree(WORKSPACE, ignore_errors=True)
    WORKSPACE = tempfile.mkdtemp(prefix="shaper-move-")
    MPR = os.path.join(WORKSPACE, "Test.mpr")
    connection = sqlite3.connect(MPR)
    try:
        connection.execute(
            "CREATE TABLE Unit(UnitID BLOB NOT NULL, ContainerID BLOB, "
            "ContainmentName TEXT, TreeConflict LONG, ContentsHash TEXT, "
            "ContentsConflicts TEXT, PRIMARY KEY(UnitID))")
        connection.execute("INSERT INTO Unit VALUES (?, NULL, '', 0, '', '')",
                           (storage._unit_key(ROOT),))
        connection.commit()
    finally:
        connection.close()
    for folder, parent in ((SOURCE, ROOT), (TARGET, ROOT), (NESTED, SOURCE)):
        storage.create_unit(MPR, {"$ID": uuid.UUID(folder).bytes_le,
                                  "$Type": "Projects$Folder",
                                  "Name": folder[:8]}, parent, "Folders")
    storage.create_unit(MPR, {"$ID": uuid.UUID(DOCUMENT).bytes_le,
                              "$Type": "Forms$Page", "Name": "MyPage"},
                        SOURCE, "Documents")


def containment_of(unit_id):
    connection = sqlite3.connect(f"file:{MPR}?mode=ro", uri=True)
    try:
        row = connection.execute(
            "SELECT ContainerID, ContainmentName FROM Unit WHERE UnitID = ?",
            (storage._unit_key(unit_id),)).fetchone()
    finally:
        connection.close()
    return (str(uuid.UUID(bytes_le=row[0])), row[1]) if row else None


fresh_model()

# --- the move itself ------------------------------------------------------
blob_before = storage.read_blob(storage.unit_path(MPR, DOCUMENT))
case("move_unit re-parents a document",
     lambda: storage.move_unit(MPR, DOCUMENT, TARGET), expect_error=False)
check("the row now names the new container",
      containment_of(DOCUMENT)[0], TARGET)
check("the containment name is kept", containment_of(DOCUMENT)[1], "Documents")
check("the blob is untouched",
      storage.read_blob(storage.unit_path(MPR, DOCUMENT)), blob_before)

check("moving where it already is reports no change",
      storage.move_unit(MPR, DOCUMENT, TARGET)["moved"], False)

case("move_unit refuses a unit with no row",
     lambda: storage.move_unit(MPR, str(uuid.uuid4()), TARGET),
     expect_error=True)
case("move_unit refuses a container with no row",
     lambda: storage.move_unit(MPR, DOCUMENT, str(uuid.uuid4())),
     expect_error=True)
case("move_unit refuses a unit into itself",
     lambda: storage.move_unit(MPR, DOCUMENT, DOCUMENT), expect_error=True)
case("move_unit refuses a cycle: a folder into its own child",
     lambda: storage.move_unit(MPR, SOURCE, NESTED, "Folders"),
     expect_error=True)
check("the refused cycle left the folder where it was",
      containment_of(SOURCE)[0], ROOT)

# --- deleting -------------------------------------------------------------
case("delete_unit refuses a container that still holds something",
     lambda: storage.delete_unit(MPR, SOURCE), expect_error=True)
check("the refused delete left the row in place",
      containment_of(SOURCE)[0], ROOT)

case("delete_unit removes an empty folder",
     lambda: storage.delete_unit(MPR, NESTED), expect_error=False)
check("the deleted row is gone", containment_of(NESTED), None)
check("the deleted blob is gone",
      os.path.exists(storage.unit_path(MPR, NESTED)), False)
case("delete_unit refuses a unit with no row",
     lambda: storage.delete_unit(MPR, NESTED), expect_error=True)

case("the emptied folder can now be deleted",
     lambda: storage.delete_unit(MPR, SOURCE), expect_error=False)

shutil.rmtree(WORKSPACE, ignore_errors=True)

print(f"\n{PASSED} passed, {FAILED} failed")
sys.exit(1 if FAILED else 0)
