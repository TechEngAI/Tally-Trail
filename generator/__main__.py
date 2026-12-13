"""Entry point: python -m generator ..."""

from generator.cli import main

# Guard: worker processes re-import this module on Windows (spawn).
if __name__ == "__main__":
    raise SystemExit(main())
