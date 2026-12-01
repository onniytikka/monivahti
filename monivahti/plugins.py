"""The plugin registry: every stage of a watch is a plain function registered under a name.

Adding a source or a notification channel means writing one function with the @plugin
decorator; the runner and the config format don't change.
"""

from collections.abc import Callable

STAGES = ("source", "extract", "condition", "action")

REGISTRY: dict[str, dict[str, Callable]] = {stage: {} for stage in STAGES}


def plugin(stage: str, name: str) -> Callable[[Callable], Callable]:
    """Register the decorated function as the `name` plugin of `stage`."""
    if stage not in REGISTRY:
        raise ValueError(f"unknown stage {stage!r}; stages are {', '.join(STAGES)}")

    def register(fn: Callable) -> Callable:
        if name in REGISTRY[stage]:
            raise ValueError(f"{stage} plugin {name!r} is registered twice")
        REGISTRY[stage][name] = fn
        return fn

    return register


def get(stage: str, name: str) -> Callable:
    """The plugin function, or a ValueError that lists the names that do exist."""
    try:
        return REGISTRY[stage][name]
    except KeyError:
        known = ", ".join(sorted(REGISTRY.get(stage, {}))) or "none"
        raise ValueError(f"unknown {stage} plugin {name!r}; known: {known}") from None
