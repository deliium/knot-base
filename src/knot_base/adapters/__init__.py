"""Inward-importing concrete adapters.

Adapters may import domain, ports and runtime. They must not import the application or
CLI layers, and exactly one adapter (``derived_store``) may write, only under XDG.
"""
