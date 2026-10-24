"""Live checks against a running Home Assistant.

Nothing here reads a credential from disk: the token is passed in the
environment by ``scripts/live.sh``, which resolves it from NodeWarden at run
time and never echoes it. See DEVELOPMENT.md ("Live testing").
"""
