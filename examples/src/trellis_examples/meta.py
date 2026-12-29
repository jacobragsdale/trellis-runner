"""Who owns the models."""

import trellis

# PORT: name the desk that owns the models, a real contact and its alert channel.
OWNER = trellis.Owner(team="Contoso Portfolio Engineering", primary="portfolio-engineering@contoso.com", slack="#contoso-portfolio-alerts")


def owned(description: str) -> trellis.Meta:
    return trellis.Meta(owner=OWNER, description=description)
