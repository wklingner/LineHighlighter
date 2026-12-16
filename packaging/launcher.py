"""PyInstaller entry point (absolute import; the package's __main__ uses a relative one)."""
import multiprocessing

from linehighlighter.app import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
