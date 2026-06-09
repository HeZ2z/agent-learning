# Account user and learning student share one ID

**Status: accepted**

1.0 introduces an account-layer **User** while keeping **Student** as the learning-layer container. A user and student are created in the same transaction, have a 1:1 relationship, and share the same public ID so `/users/{id}` can expose account profile data while `/students/{id}` and student subresources continue to own learning profiles, paths, sessions, and material study data. This supersedes ADR-0016's student-only identity choice: the product needs a real user profile page, but reusing one ID avoids immediately rewriting the whole learning loop around a separate account foreign key.
