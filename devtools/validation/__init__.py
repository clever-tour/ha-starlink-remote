"""Local stand-ins for the validation GitHub runs on this repository.

`validate_repo.py` implements the hassfest and HACS rules that matter for a
custom integration, `scan_secrets.py` the credential gate. Both run offline, so
a bad build is caught before anything is pushed - no public tag, release or
failed action run.
"""
