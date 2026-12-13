# Copyright and Attribution

## Exact Attribution

**Project By Madhav Harish and Team**

## Copyright Notice

**Copyright © 2026 Madhav Harish and Team. All rights reserved, subject to applicable third-party licenses.**

## Third-Party Libraries and Assets

Third-party libraries and assets remain subject to their respective licenses. Please refer to the dependencies listed in `package.json` (frontend) and `backend/requirements.txt` (backend), as well as any license files bundled with those dependencies.

## Limits of Client-Side Protection

- Frontend components, file permissions, and any password workflows **do not** make source code impossible for every administrator or software tool to modify.
- Client-side restrictions are cosmetic/enforceable only to the extent backed by the server; they cannot guarantee protection against users with direct access to the repository, build artifacts, or deployment environment.
- No anti-debugging behavior, destructive scripts, hidden tracking, or mechanisms that interfere with legitimate users are introduced by this project.

## Recommended Practices (Private Repository, Access Control, Backups, and Commit History)

To protect project ownership and maintain an auditable history, follow these recommended practices:

- **Private Repository**: Host the source code in a private Git repository with strict access control.
- **Access Control**: Grant repository access only to authorized owners/maintainers. Use role-based permissions (read/write/admin) as appropriate. Rotate access when team members leave.
- **Backups**: Maintain regular backups of the repository, configuration, and deployment artifacts in secure, separate locations.
- **Commit History**: Preserve the full commit history (do not squash away ownership history unnecessarily). Use signed commits if possible, and require code reviews for changes.
- **Secure Deployment**: Restrict deployment credentials, environment files, and server access. Never commit secrets (passwords, API keys, tokens) to the repository.
- **Least Privilege**: Run services with least privilege OS permissions and network restrictions appropriate for your environment.

## Safe Owner-Only Maintenance Procedure (When Editing the Copyright Configuration)

The copyright attribution configuration is stored in `src/config/copyright.config.json` and rendered via `src/components/common/CopyrightNotice.tsx`. The frontend UI does **not** expose any public editing interface for this configuration.

**If secure owner-only editing infrastructure does not exist in this deployment:**

1. **Use private repository access**: Only repository owners/maintainers with write access to the private repository may modify the configuration.
2. **Edit locally with OS permissions**: Make changes to `src/config/copyright.config.json` on a secure, owner-controlled machine. Ensure appropriate file permissions are set on the repository and configuration files.
3. **Review and commit**: Review the changes, commit them with a clear message, and push to the private repository following your team's review process.
4. **Rebuild and deploy**: Rebuild the frontend (`npm run build`) and redeploy the application using your secure deployment pipeline. Restart services as required.

**Additional infrastructure that would be required for password-authenticated editing:**

- **Authenticated administrative backend**: A secure backend with user accounts, sessions/tokens, and role-based authorization (owner/admin only).
- **Secure credential storage**: Server-side password hashing (e.g., bcrypt/argon2), secure session management, and protection against brute force attacks.
- **Protected API endpoints**: Authenticated, authorization-checked endpoints to read/update configuration, with CSRF protection, rate limiting, and audit logging.
- **Secrets management**: Credentials must never be exposed to the frontend (no `VITE_` env vars, no bundled secrets, no client-side validation of privileged credentials).
- **Transport security**: HTTPS in production, secure cookie flags (HttpOnly, Secure, SameSite), and protection against common web vulnerabilities.

**Note:** No password prompt or default credentials have been added. The configuration remains read-only through the normal public UI.
