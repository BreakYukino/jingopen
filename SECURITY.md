# Security and privacy

## Reporting

Do not include API keys, administrator tokens, private chats, personal data, model credentials or production archives in a public issue. Contact the repository maintainer privately for a vulnerability that requires sensitive evidence.

## Local-only files

The following are intentionally ignored by Git:

- `.env`, `apikey.txt`, `admin_token.txt`, `voice_config.json`
- `data/processed/`, `data/backups/`, `private/`, `config/private/`
- private chat export directories

If a credential is ever committed, revoke or rotate it before rewriting Git history. Deleting the current file is not sufficient because older commits retain it.

## Deployment boundary

AImemory is designed for loopback-only local use. Review authentication, host validation, transport security and data retention before exposing it to another machine or the public internet.
