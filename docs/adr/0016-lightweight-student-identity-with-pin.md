# Use lightweight student identity with an optional PIN

**Status: superseded by ADR-0018**

1.0 uses a lightweight student identity so demo users can recover learning data across browser sessions without building a full account system. A student is created or recovered by display name and an optional 4-6 digit PIN; PINs are stored only as hashes.

**Considered Options**

- Continue using a fixed demo student.
- Build full authentication with email, OAuth, JWT, password reset, and authorization middleware.
- Add lightweight display-name plus optional PIN recovery.

**Decision**

Use the lightweight display-name plus optional PIN flow. Learning sessions must belong to an ensured student, but the API does not introduce JWT authorization, email verification, password reset, or an admin permission model for 1.0.

**Consequences**

The product can show continuity for the same student while keeping the implementation focused on the 408 preparation loop. This is an identity recovery mechanism for demo and learning continuity, not a production-grade authentication system.
