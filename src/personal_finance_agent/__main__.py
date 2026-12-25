"""Allow ``python -m personal_finance_agent``."""

import sys

from .cli import main

sys.exit(main())
