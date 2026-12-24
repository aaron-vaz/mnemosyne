---
paths:
  - "**/*.kt"
  - "**/*.kts"
---
# Kotlin Code Style

## Core Principle — Write Kotlin, Not Java in Kotlin Syntax

Never write Kotlin like Java dev: a line that translates one-to-one back to Java has a Kotlin way; find it.

**Exception: code consumed from Java.** Java callers exist → follow Java interop conventions (see
[Java Interop](#java-interop)), keep Java-friendly shape. Verify Java caller actually exists (grep for class in `*.java` files, check module's consumers). "Might be called from Java someday" not reason.

Check neighbouring files and repo conventions before applying anything below; repo's established style beats this
file (see Testing).

## Null Safety

- Prefer `?.`, `?:`, `let`, smart casts over `!!`. `!!` only when invariant guaranteed and comment or
  `requireNotNull`/`checkNotNull` message add nothing.
- Treat Java platform types (`String!`) as nullable at boundary: declare type explicitly
  (`val name: String? = javaObj.name`) when Java side can return null.
- `lateinit` only for framework-injected state (DI, test setup); never domain data. Prefer constructor injection.
- `Optional` only at Java boundaries; never in Kotlin signatures.

## Immutability & Data

- Change immutable values with `copy()`, not `withX()` methods.
- **Read-only is not immutable.** Defensive copy (`toList()`, `toSet()`, `toMap()`) when storing collection received
  from outside or returning internal mutable state. Never expose `MutableList` through `List` return type without copy.
- Single-field wrapper for type safety = `@JvmInline value class` (`EmployeeId`, `CustomerId`), not `data class`.
- Stateless marker/singleton = `data object` (free `toString`), not plain `object`.
- Closed hierarchies = `sealed interface`/`sealed class` with exhaustive `when` and **no `else` branch**, so new
  subtypes fail compilation.
- Fixed sets = `enum class`: use `entries` (not `values()`); give enums properties/functions rather than parallel
  `when` in another file.
- `Path` (`java.nio.file.Path`, `kotlin.io.path.*`) for file paths, never `String`.
- `typealias` for long generic or function types; not domain concepts (use value class).

## Functions

- Default parameters over overloads. Named arguments for booleans and several same-typed parameters; no mixing
  named and positional in one call.
- **Extension or top-level functions over util classes** (`object`, statics, `companion object` of helpers): operates
  on type → extension; no natural receiver → top-level.
- **Extension vs member property:** member for type's own state, identity or concept; extension for derived view on
  type you don't own, or on own type for another layer (`val Report.dto`); no backing field or state.
  Getter cheap, pure, idempotent, non-throwing, else function (`loadX()`, `toX()`). Member always wins: never duplicate a member or
  reuse a stdlib/member name with different semantics.
- No function that only forwards arguments; no one-line helper wrapping stdlib call.
- **Operators where possible.** Method meaning matches operator convention → `operator fun`, not named method
  (`get/set`, `contains`, `plus/minus/times`, `plusAssign`, `unaryMinus`, `invoke`, `compareTo`, `iterator`,
  `rangeTo/rangeUntil`, `componentN`, `getValue/setValue`); `infix` for readable two-operand domain call. Keep
  conventional meaning (never `plus` that mutates, `get` with side effects); never cleverness where named method is clearer.
- `inline fun <reified T>` factory over passing `SomeType::class.java` at call sites.
- `@Deprecated` in new code uses `ReplaceWith`, and `DeprecationLevel.ERROR` when migration mechanical.
- Function taking `Boolean` flags that change behavior → two functions or enum.
- **Library ships a Kotlin extension or DSL for the call → use it, not the Java overload** (`bodyToMono<T>()` over
  `Foo::class.java` or `ParameterizedTypeReference`, `await*` over `.block()` in `suspend` code).
- `fun interface` for single-method callbacks, so callers pass lambdas.
- `use {}` for closeables, not `try/finally`; string templates, not concatenation.

## Classes & Objects

- Constructor injection; no field injection. Unused injected dependencies = dead code.
- No getter/setter pairs, no `Impl` suffix, no `Abstract*` base class when interface with default methods does it.
  Internal implementations of public interface are `Real*` (`RealReadoutCaptor`).
- Composition over inheritance. Forwarding every call to wrapped instance = `class Foo : Bar by impl`.
- Visibility: `private` default; `internal` for module-internal; public only for actual API. Everything
  `final` by default — no `open` unless subclass exists (framework-proxied classes handled by
  `kotlin-spring` / all-open plugin, not sprinkled `open`).
- `object` for real singletons only; stateless collection of functions = top-level functions.

### Top-Level Constants and Functions — Not `companion object` or Util `object`s

**Constants, helper functions, factories = top-level declarations.** Never `companion object` that only holds
them, never `object FooUtils`/`FooHelper` (or `class` with `@JvmStatic` statics) that only holds functions.

- Constants: `const val` (or `val` for non-primitive) in same file as class using them. `private const val` default;
  drop `private` only when something outside file genuinely needs it.
- Helpers used by one class: `private` top-level functions in that file. Used wider: top-level or extension functions
  in concern/type-named file (see File Organization).
- Factories = **file-level functions** named like type (`fun ReadoutClient(...): ReadoutClient`), over
  `companion object { fun create() }`. Singleton/default instances = top-level `val`s (`by lazy` if expensive).
- `object` for real singleton with identity or state. Reserve `companion object` for things needing instance:
  interface implementations and `@JvmStatic`/`@JvmField` interop.

## Namespacing Top-Level Declarations

- **Least visibility first.** Top-level declarations `private` by default, `internal` when module needs them, public
  only for real API.
- **Package is namespace.** Organise by feature/domain, not kind (`...utils`, `...constants`, `...helpers`); never
  catch-all or root package for public top-level.
- **Names carry own context:** `MAX_NOTE_LENGTH`, `parseReadoutId()`, not `MAX_LENGTH`, `parse()`. Private constant used
  by one class can stay short.
- **Extensions on widely used types scoped:** `private/internal`, or specific name in feature package (domain
  receiver: public fine). Never public extensions named like stdlib function.
- **File name = concern** (see File Organization); no grab-bag `Constants.kt`/`Functions.kt`/`Utils.kt`.
- **No top-level mutable state** (`var`, mutable collections): shared state belongs in class with owner or DI bean.
- **Collisions resolved at import** (`import com.a.Foo as AFoo`), not by prefixing names.
- **Prefix on several functions = missing namespace** (`jsonEncode`, `jsonDecode`): own file/package, receiver type, or
  class holding dependencies. Named `object` only where qualified call site is the point (`Json.encode(x)`) and
  functions share no state with type.

## Collections

- Collection operations (`map`, `associateBy`, `groupBy`, `sumOf`, `buildList`) over index loops and mutable accumulators.
- `firstOrNull()`/`singleOrNull()` when empty possible; `first()` only when emptiness is bug and exception wanted.
- `Sequence` only for large data or lazy multi-step chains with early termination.
- No chained transformations obscuring simple logic; split into named steps when reader can't follow in 30 seconds.

## Control Flow

- `if` for two branches, `when` for three+. `when (subject)` for type or value matching, bare `when { }` for
  boolean conditions; no `is` checks mixed into boolean `when`.
- Guard clauses and early returns (see code-style.md). `?: return`/`?: continue` keeps happy path flat.

## Scope Functions

Use only when adding clarity. **Removing scope function makes code equally or more readable → remove it.**

- `apply` for builder/DSL configuration, `let` for transform or non-null block, `also` for side effects,
  `takeIf/takeUnless` for conditional values, `fold` for accumulation.
- **Never `run` or `with`.**
- No pointless `let` on non-null (`name.let { it.length }`); no nested scope functions; no chained
  `let { }.run { }.also { }`.
- No redundant `this.` in extension functions or methods — use implicit receiver.

## Error Handling

- Validate with `require` (arguments), `check` (state), `requireNotNull`/`checkNotNull`, `error("msg")` (unreachable,
  missing registry entry); no `if (!x) throw IllegalArgumentException(...)`.
- Catch **specific** exception types. Not `Exception`, not `Throwable`; let NPE/`IllegalStateException`/OOME propagate as
  bugs they are.
- `runCatching` catches *everything* (programming errors, `CancellationException`, JVM errors). Only on
  happy-path-only code where any failure converts to `Result`, with `fold`/`getOrElse`; never when error types need
  distinguishing, never in coroutine code without rethrowing `CancellationException`.
- Never discard exception context: no `catch (_: X)`, log and chain — `catch (e: X) { log.warn("...", e); throw
  Wrapped(cause = e) }`.
- Return `null` or sealed result type for *expected* absence/failure; exceptions for bugs and exceptional conditions.

## Coroutines

- `suspend` functions over blocking calls. No `runBlocking` in production code (tests: see Testing), no `.block()` inside
  coroutines — use `suspend` + `awaitFirst()`/`awaitSingle()`/`asFlow()`.
- Structured concurrency: every coroutine belongs to scope tied to lifecycle. No `GlobalScope`.
- `coroutineScope { }` when one child's failure should cancel siblings; `supervisorScope { }` for independent
  parallel work. Shared `CoroutineScope` across independent listeners needs `SupervisorJob` per listener.
- `async` always paired with `await()` — fire-and-forget `async` swallows exceptions; use `launch`.
- Never swallow `CancellationException`: catch and rethrow, or catch narrower types.
- `Flow`: `flowOn(dispatcher)` to change context (never `withContext` inside `flow { }`); `channelFlow { send() }` when
  emitting from several coroutines; `flow { emit() }` single-coroutine only. Expose `Flow`, keep `MutableSharedFlow`
  / `MutableStateFlow` private behind read-only view.
- Dispatchers: shared `Dispatchers.Default`/`IO` fine on JVM server; long-lived daemon gets own named
  `Executors`-backed dispatcher. Inject dispatchers (or delays) where tests need control.
- Make time and delays injectable (`var delay: suspend (Long) -> Unit`) so tests run retry/backoff instantly.
- No blocking I/O on `Dispatchers.Default`; wrap blocking calls in `withContext(Dispatchers.IO)`.
- No `Thread.sleep` in coroutine code; use `delay`.

## Naming & Formatting

- No meaningless names: `Util`, `Manager`, `Wrapper`, `Helper`.
- **Booleans: no `is` prefix** on properties or locals (`qualified`, not `isQualified`). Functions may use it (`isEmpty()`).
- Trailing commas in multi-line parameter lists, argument lists, collection literals.
- No annotating types compiler infers: no `val x: String = "a"` on locals, **no redundant type arguments**
  (`listOf(a, b)`, `ChangeChannel(name, UUID::toString, UUID::fromString)`). Keep only where inference fails:
  empty collections, untyped `mockk<T>()`, `MutableSharedFlow<T>()` with no seed.
- `@Suppress` only on narrowest scope with reason; no blanket suppression.
- Comments explain non-obvious *why* in code's own terms. Never narrate task numbers, design-doc decisions, or
  spec scenario names. KDoc (`/** */`) on public API; `@see` for related types.

## Imports

- No wildcard imports — explicit only (`import kotlin.test.*`, `import org.junit.jupiter.api.Assertions.*` included).
- Normal `import` by default. Inline FQN only for actual name collisions, not habit. Inline FQN already in
  file is drift, not precedent: new code imports type, existing FQNs converted when touched.

## File Organization

- **Name extension and top-level function files like stdlib does:** plain nouns, no `Utils`/`Extensions`/`Helper` suffix.
  - **Extensions on type**: plural of receiver type (`Paths.kt`, `Readouts.kt`); family of types in family's plural
    (`Collections.kt`).
  - **Top-level functions with no receiver**: plain noun for concern (`Preconditions.kt`, `Retries.kt`).
  - Never `*Utils.kt`, `*Util.kt`, `*Helper(s).kt`, `*Extensions.kt`, `*Ext.kt`, or bare `Utils.kt`/`Common.kt`.
- One primary declaration per file, named for it. File named for purpose rather than type may trip ktlint's
  filename rule; suppress with `@file:Suppress("ktlint:standard:filename")`.
- Keep coupled code together (annotation with its provider/processor); keep `data class` and extensions forming
  its public API in separate files.
- `internal/` subdirectory for implementation detail hidden from module consumers.
- `@PublishedApi internal` for non-public symbols touched by public `inline`/`reified` function.
- Repos with explicit-API mode: declare visibility and return types for public declarations explicitly.

## Idiomatic Gotchas

- `Pair`/`Triple` only locally; return small `data class` from public functions.
- DSLs: lambdas with receivers (`Foo.() -> Unit`) with `@DslMarker` for nested builders.
- Coroutine `Mutex` over `synchronized` blocks; `@Synchronized` only on Java-facing method.

## Logging

- Logger = **top-level `private val`** in file, not `companion object` field (same rule as constants):
  `private val log = LoggerFactory.getLogger("com.example.Foo")` or repo's KotlinLogging equivalent
  (`private val log = KotlinLogging.logger {}`). Match repo's logging library.
- Never `println`/`print`/`printStackTrace` in committed code. Use logger, exception as last argument.
- Parameterized messages or lambda form so disabled levels don't build string.

## Time

- Inject `java.time.Clock` (or repo's equivalent), read time from it. Never call `Instant.now()`,
  `LocalDate.now()`, `System.currentTimeMillis()` or `Clock.systemUTC()` inside logic. Tests inject `Clock.fixed(...)`.
- `kotlin.time.Duration` (`5.seconds`) over raw `Long`/`Int` millis or seconds in signatures and constants. Bare number
  whose unit not in type must carry it in name (`timeoutMillis`).
- Exception: `java.time.Duration` (`Duration.ofMinutes(5)`) at Java boundaries, and in Spring Boot
  `@ConfigurationProperties` classes.
- `Instant` for points in time, `LocalDate`/`LocalDateTime` only for zoneless calendar values; never `Date`/`Calendar`.

## Data Classes, Entities & Equality

- **JPA/Hibernate entities not `data class`es** (equality over lazy proxies and generated ids breaks, `copy`
  bypasses persistence state). Regular class with `kotlin-jpa` (no-arg constructor) plus an explicit
  `allOpen { annotation("jakarta.persistence.Entity") ... }` block for proxies — `kotlin-spring` does not open entities. Explicit identity-based `equals`/`hashCode` only if persistence layer needs them.
- No arrays (`ByteArray`, `Array<T>`) as `data class` properties — compare by reference. Use `List<T>`, or
  override `equals`/`hashCode` with `contentEquals`/`contentHashCode`.
- `data class` with `private` constructor still exposes `copy()` — don't rely on privacy for invariants
  unless compiler warning for it addressed (check repo's Kotlin version).

## Banned in Committed Code

- `TODO()` and `println` (use logger; no `TODO()` throwing at runtime — open ticket instead).
- Blanket `@Suppress`, and `@Suppress("UNCHECKED_CAST")` where `reified` type parameter, `as?` or restructured API
  works. Suppression truly needed → narrowest scope plus one-line reason.
- `Any`/`Any?`-typed APIs where generic or sealed type works; `as` casts replaceable by smart cast or `when (x) { is ... }`.
- Commented-out code and dead `private` functions/properties.

## Formatting & Lint Tools Decide

- ktlint/Spotless/detekt (whichever repo configures) authoritative for formatting and style. No hand-formatting
  against them, no reflowing file you aren't changing, no `@Suppress`/`.editorconfig` exceptions just to
  pass check. Run formatter task (`spotlessApply` or `ktlintFormat`) rather than editing whitespace by hand.
- Tool enforces it and disagrees with this file → tool wins; tool silent → this file applies.

## Serialization

- Use library repo already uses (check build manifest — Jackson with Kotlin module, or `kotlinx.serialization`);
  don't introduce other.
- Jackson's Kotlin module binds constructor properties by name: no `@JsonProperty` boilerplate unless JSON name
  differs. `@field:`/`@get:` use-site targets for annotations that must land on field/getter.
- Enums: serialize by stable name, never ordinal; unknown-value handling is deliberate decision.

## Newer Language Features

- **Read Kotlin version from build manifest (`build.gradle.kts`/version catalog/`pom.xml`) before using newer
  features**, never assume from memory.
- Version supports feature removing workaround (e.g. `entries` over `values()`) → use it; project on older version →
  don't, and don't "upgrade" build to get it.
- Experimental APIs (`@OptIn`, `@ExperimentalXxx`) need explicit decision and narrowest opt-in scope — never
  module-wide `-opt-in` flag to silence warning.

## Gradle Kotlin DSL (`*.gradle.kts`, `*.kts`)

Build scripts are Kotlin too: same top-level/immutability/naming rules apply, plus:

- Dependencies and plugin versions from **version catalog**; no hard-coded versions or scattered string coordinates.
- Type-safe accessors over string lookups.
- Lazy task APIs: `tasks.register`/`named`/`configureEach`, not `create`/`getByName`/`all`/`afterEvaluate`.
- Shared build logic in convention plugins (`buildSrc` or `build-logic`), not copy-pasted blocks.
- Pin toolchain (`jvmToolchain(N)`), treat compiler warnings as errors where repo already does.
- Scripts stay declarative: no I/O or network at configuration time, no mutable top-level `var`s for state.

## Java Interop

Applies only when Java code calls this Kotlin (or code is library for mixed callers). Kotlin-idiomatic form
stays default everywhere else.

- `@JvmStatic`, `@JvmField`, `@JvmOverloads`, `@JvmName` (incl. `@file:JvmName("Notes")` over `FileNameKt`), `@Throws` as Java needs.
- `const val` for compile-time constants Java needs; `companion object` acceptable here (exception to
  "no `companion object` constants" rule above).
- Prefer Java-friendly types at boundary (`List`, `Map`, `Function`/`Supplier`) over Kotlin-only (`Sequence`,
  `suspend`, `Result`, inline value classes — mangled).

## Testing (Kotlin)

Generic structure (Given/When/Then, fixtures, commands) in `testing.md`. Kotlin specifics:

- **Check neighbouring tests first.** Repo's established test conventions outrank this file and `testing.md` — e.g.
  some repos use `snake_case` test names with no Given/When/Then. Follow repo; don't "fix" it.
- **Names:** backticks with spaces — `` fun `should return calculator for metric type`() ``.
- **Assertions:** match the repo — `kotlin.test` (`kotlin.test.assertEquals`) or JUnit 5
  (`org.junit.jupiter.api.Assertions.assertEquals`); a repo without a `kotlin.test` dependency can only use JUnit 5.
  Default to pure JUnit 5; do not introduce AssertJ into a file that doesn't already use it, and never mix AssertJ and
  JUnit assertions in one file. Individual imports, no wildcards.
- **`@Test`:** `org.junit.jupiter.api.Test`, not `kotlin.test.Test`.
- **Parameterized:** `@ParameterizedTest` with `@EnumSource`/`@ValueSource`/`@MethodSource`.
- **Field initialization:** `var x: Type = default` when a sensible default exists; `lateinit var` only for fields with
  no default, set in `@BeforeEach`.
- **Coroutines:** exactly one `runTest` wrapping the whole test body (`fun \`...\`() = runTest { ... }` or a block
  inside). Not `runBlocking`, not several builders per test, and don't return `TestResult` from a non-`runTest` function.
  `runBlocking` only when a real clock is needed (`runTest`'s virtual clock skips `delay`). Don't copy a neighbour's
  `runBlocking`.
- **Exception assertions** go under `// Then`, never `// When`. `// When` captures the action as a lambda; `// Then`
  asserts. Applies to non-suspend tests too. `org.junit.jupiter.api.assertThrows` does not accept suspend lambdas, so
  capture a `suspend { }` and call it inside the assertion:
  ```kotlin
  // When
  val action = suspend { mySuspendFun() }

  // Then
  val thrown = assertThrows<MyException> { action() }
  assertEquals("expected message", thrown.message)
  ```
- **JSON ↔ data class:** verify the mapping (nullable vs non-nullable fields); test both `null` and `{}` for optional
  fields. Enum constants in test data match production exactly (`SOME_CONSTANT`) — check `src/main/kotlin/` if a test
  fails.

### Mockk

- **Mockk** is the mocking library for Kotlin — not Mockito.
- **Class level:** mocks with default stubs (returns empty/false) + the service under test.
- **Per test:** all data (ids, flags, ...) declared inside the test, never as class fields.
- **Test data objects:** a single `data` variable of the full type; reference `data.field` in `verify`. Do not split it
  into separate field variables.
  ```kotlin
  val data = ReportPayload(
      sections = mapOf("SUMMARY" to listOf<Any>()),
      recommendations = emptyMap(),
  )
  coEvery { fetchService.buildPayload(entityId, enabled, baselineId) } returns data
  // ...
  coVerify { repo.upsert(Report(runId, entityId, enabled, data.sections, emptyMap())) }
  ```
- `coEvery`/`coVerify` for suspend functions; `every`/`verify` otherwise. Type arguments on `mockk<T>()` stay (inference
  can't supply them).
- **No relaxed mocks by default** (`mockk(relaxed = true)`): they hide unstubbed calls. Stub what the test needs; use a
  relaxed mock only for a collaborator the test truly ignores, and say why.
- **Verify precisely:** `verify(exactly = n)`/`coVerify(exactly = n)` when the count matters, `verify { ... wasNot Called }`
  for "never", and `confirmVerified(mock)` where unexpected extra calls would be a bug.

### Test data factories

- Build test data with **top-level factory functions with default arguments** (`fun aReport(id: UUID = randomUuid(),
  status: Status = Status.OPEN) = Report(id, status)`), overriding only what the test is about. No builder classes, no
  shared mutable fixtures, and no `object TestData` grab-bag.
- Keep a factory next to the tests that use it, in a concern-named file (`ReportFixtures.kt`); share across modules
  only through a test-fixtures source set.
