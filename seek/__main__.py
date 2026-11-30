import sys

from . import early

early.start()  # before the rest of Seek is imported: see early.py

from .app import main  # noqa: E402

sys.exit(main())
