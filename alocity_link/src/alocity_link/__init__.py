"""Alocity Link — resident sync and credential automation for the Alocity platform.

Reads a vendor resident export (FTP, SFTP or a watched local folder), reconciles it
against the Alocity user directory, and drives user creation, access-group assignment,
selfie invitations and mobile credentials through the Alocity Integration Management API.

Built from the Williams Island Link proof of concept (spec v5, August 2026).
"""

__version__ = "1.0.0"

APP_NAME = "Alocity Link"
APP_SLUG = "alocity-link"
SERVICE_NAME = "AlocityLink"
SERVICE_DISPLAY_NAME = "Alocity Link Sync Service"
SERVICE_DESCRIPTION = (
    "Synchronises the vendor resident export with the Alocity access-control platform: "
    "creates users, assigns access groups, sends selfie invitations and issues mobile "
    "credentials."
)
VENDOR = "Alocity"

__all__ = [
    "__version__",
    "APP_NAME",
    "APP_SLUG",
    "SERVICE_NAME",
    "SERVICE_DISPLAY_NAME",
    "SERVICE_DESCRIPTION",
    "VENDOR",
]
