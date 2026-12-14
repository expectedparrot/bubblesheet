__version__ = "0.1.0"


def from_paper(project):
    """Return native EDSL Results from the last report for a BubbleSheet project."""
    from .native import from_paper as load
    return load(project)
