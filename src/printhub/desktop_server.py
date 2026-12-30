"""The server process of the installed app. It has its own module name because scripts/run-printhub.ps1, on a PC
that also runs a checkout, stops every process whose command line says "printhub serve"."""

from .__main__ import main

if __name__ == "__main__":  # not in the worker processes, which import this file again
    main(["serve"])
