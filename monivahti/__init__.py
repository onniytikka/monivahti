"""Monivahti: a general-purpose watcher.

A watch has four stages, each a small plugin chosen by name in the watch's config:
source (fetch data) -> extract (pull out a record) -> condition (does it matter?) -> actions
(tell someone). The runner stores every run, and an event for each distinct record that met
its condition, so the same record never triggers twice.
"""
