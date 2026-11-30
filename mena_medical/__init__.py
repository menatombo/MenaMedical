"""Mena Medical: offline-first emergency first-aid reference (engineering prototype).

DEVELOPMENT BUILD. This package currently ships only synthetic, nonclinical test
fixtures. Nothing in it is medical guidance. See docs/ARCHITECTURE.md.
"""

APP_NAME = "Mena Medical"
APP_VERSION = "0.1.0.dev0"
BUILD_KIND = "nonclinical-engineering-prototype"

# Build-level switch. Clinical content support does not exist in this build.
# Even if configuration requests clinical content, ContentGate fails closed
# to synthetic-only mode while this is False. See mena_medical/config.py.
CLINICAL_CONTENT_SUPPORTED = False

__all__ = ["APP_NAME", "APP_VERSION", "BUILD_KIND", "CLINICAL_CONTENT_SUPPORTED"]
