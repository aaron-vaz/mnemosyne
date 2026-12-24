---
paths:
  - "**/*.kt"
  - "**/*.kts"
  - "**/*.java"
---
# Spring Code Style

## Prefer Jakarta Validation Over Manual Checks

Single-field validation that Bean Validation can express goes on property as annotation, never as `require(...)` in `@PostConstruct` validator, `init` block, or service method.

**Why:** annotations fail at binding with property named, visible on declaration, don't drift from it. Hand-written check usually written because annotation "doesn't apply" to type, but Hibernate Validator (on classpath through Boot) covers more than Jakarta, e.g. `@DurationMin`/`@DurationMax` for `java.time.Duration` where `@Positive` does not apply.

- Before writing any `require`/`check`/`if (...) throw` on one field's value, check if annotation covers it: `@Positive`, `@PositiveOrZero`, `@Min`/`@Max`, `@NotBlank`, `@Size`, `@Pattern`, `@NotEmpty`. For `java.time.Duration` use `@DurationMin(inclusive = false)` for strictly positive (`org.hibernate.validator.constraints.time`).
- Kotlin: use `@field:` use-site target. Owning class needs `@Validated` (config properties) or `@Valid` at entry point. Nested objects/map values need `@field:Valid`.
- Keep manual code only for rules annotation cannot state: cross-field (a ≤ b, sum fits budget), cross-module, or anything needing runtime state. Custom class-level constraint possible but usually not worth it over clear validator for one or two cross-field rules. Also keep a check in a public function callers can invoke without Spring.
- Import `jakarta.validation`: `javax.validation` is inert on Spring Boot 3+.
- Share a bound as a `const val` between the annotation and any code that checks the same range.
- Durable explanation from `require` message moves to annotation's `message` or property's KDoc.
- When reviewing, flag hand-rolled single-field checks same way.

## Validation Needs a Provider at Runtime

- No `jakarta.validation-api` jar → `@Validated` is silently skipped.
- API jar without a provider (another dependency can pull the API in transitively) → startup fails with `NoProviderFoundException`, even for valid config.
- Provider present (Hibernate Validator, `spring-boot-starter-validation`) → constraints enforced.
- A library that validates its properties ships the provider: `compileOnly` the API, `runtimeOnly` the starter (check the published POM has it at runtime scope), and put the provider on the test classpath. If it uses Hibernate Validator's own constraints (e.g. `@DurationMin`), it also needs `compileOnly` on Hibernate Validator. Documenting that consumers must add it is not enough.
- Test that it runs: an `ApplicationContextRunner` test with an invalid value must fail startup and name the property. Valid values alone cannot tell a working constraint from an ignored one.
