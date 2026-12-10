# Writing for people

Use plain, direct language in documents and responses. Describe what something
does or means instead of using vague jargon or abstract labels. Use technical
terms only when they describe something precise and help the reader understand.
The reader should not have to translate the wording to understand the point.

# Python conventions

Use Python's `StrEnum` when string values are reused and an enum fits the domain,
such as learning states or relationship types. Do not introduce enums for every
string literal.

Use Ruff for linting and formatting, and ty for type checking:

```sh
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

# Database work and threads

Never spawn raw threads or ad hoc in-process thread pools that query the database
or check out database connections. This is prohibited in tests and production
code. These threads add connection demand beyond the application's configured
worker concurrency and can exhaust the connection pool. Explicitly checking out
and returning a pooled connection does not make this acceptable.

Use background jobs for parallel database work in production. When tests need
real database concurrency, use separate processes, each with its own connection
pool.

Each database belongs to one repository. Do not add cross-repository behavior.

# Implementation and validation

When behavior changes, update the README and the relevant project documentation
in the same change.

Use pytest and keep tests minimal. Focus on real behavior we add, not behavior
handled by libraries or frameworks. Coverage can grow later.

Do not leave accessory code used only for validation in the repo. Run one-off
checks outside it or delete them afterward. Keep small debug or smoke scripts
only when they remain useful.

Small, maintainable JSON fixtures are welcome as the data shapes settle, but
they have the lowest priority.
