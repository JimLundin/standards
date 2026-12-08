import json
lazy from collections.abc import Mapping, Sequence

from checks.base.schema import JsonValue
from checks.base.values import required
from ordered.types import FrozenList, FrozenOrderedDict
from standards_testkit.cases import Case
from standards_testkit.helpers import decode_json, entry
from standards_testkit.recordings import recorded

from standards_typescript.rules.knip import KnipFields
from tests.cases import BASELINE, EXAMPLE, RECORDED

DEPENDENCIES = FrozenList(("dependencies", "devDependencies"))


INDEX = (EXAMPLE / "packages/core/src/index.ts").read_text()


CASING = """export const upper = (text: string): string => text.toUpperCase();

export const lower = (text: string): string => text.toLowerCase();
"""


CASED = """import { describe, expect, it } from "@effect/vitest";
import { lower } from "./casing.ts";

describe(lower, () => {
  it("lowers a name", () => {
    expect.hasAssertions();
    expect(lower("Ada")).toBe("ada");
  });
});
"""


def casing(imported: str, name: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "packages/core/src/casing.ts": CASING,
        "packages/core/src/casing.test.ts": CASED,
        "packages/core/src/index.ts": (
            f'import {{ {imported} }} from "./casing.ts";\n'
            + INDEX.replace("${greeting.name}", f"${{{name}}}")
        ),
    })


HELPER = FrozenOrderedDict({
    "packages/core/test/named.ts": 'export const named = "Ada";\n'
})


def piped(manifest: str) -> FrozenOrderedDict[str, str]:
    fields = decode_json((EXAMPLE / manifest).read_text(), dict[str, JsonValue])
    keys = FrozenList(fields)
    at = min(keys.index(key) for key in DEPENDENCIES if key in fields)
    piping = {
        **dict(tuple(fields.items())[:at]),
        "scripts": {"pipe": "wasm-pack build ../crates/web"},
        **dict(tuple(fields.items())[at:]),
    }
    return FrozenOrderedDict({manifest: f"{json.dumps(piping, indent=2)}\n"})


def named_exception(path: str, names: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "exceptions.toml": (
            "[[exception]]\n"
            f'path = "{path}"\n'
            'rule = "unused"\n'
            'reason = "a Rust tool installed outside npm"\n'
            f"names = {names}\n"
        )
    })


NAMED = """import { describe, expect, it } from "@effect/vitest";
import { named } from "../test/named.ts";

describe("named", () => {
  it("names Ada", () => {
    expect.hasAssertions();
    expect(named).toBe("Ada");
  });
});
"""


CLI = FrozenOrderedDict({
    "src/cli.ts": (
        'import { Effect } from "effect";\n'
        'import { shout } from "./extra.ts";\n'
        "\n"
        'Effect.runSync(Effect.sync(() => shout("Ada")));\n'
    ),
    "src/extra.ts": (
        "export const shout = (text: string): string => text.toUpperCase();\n"
    ),
})


KNIP = (EXAMPLE / "knip.json").read_text()


def exporting_every_source() -> str:
    path = EXAMPLE / "packages/core/package.json"
    export = '"exports": "./src/index.ts"'
    text = path.read_text()
    assert export in text
    return text.replace(
        export, '"exports": {".": "./src/index.ts", "./*": "./src/*.ts"}'
    )


def depending_on_vue() -> str:
    path = EXAMPLE / "packages/ui/package.json"
    used = '"react": "19.3.1"'
    text = path.read_text()
    assert used in text
    return text.replace(used, f'{used},\n    "vue": "3.5.13"')


GENERATED = FrozenOrderedDict({
    "packages/core/src/core.ts": (
        "export const kept = 1;\n\nexport const spare = 2;\n"
    ),
    "packages/core/src/generated/api.ts": (
        "export const fresh = 1;\n\nexport const stale = 2;\n"
    ),
    "packages/core/src/index.ts": (
        'export { kept } from "./core.ts";\n'
        'export { fresh } from "./generated/api.ts";\n'
        f"{INDEX}"
    ),
    "exceptions.toml": (
        "[[exception]]\n"
        'path = "packages/core/src/generated/**"\n'
        'rule = "unused"\n'
        'reason = "a fixture"\n'
    ),
})


def with_unused_dev_dependency() -> str:
    path = EXAMPLE / "packages/ui/package.json"
    used = '"@types/react": "19.3.0"'
    text = path.read_text()
    assert used in text
    return text.replace(used, f'{used},\n    "left-pad": "1.3.0"')


TABBED = """export const double = (value: number): number => {
\treturn value * 2;
};
"""


def unsorted_package() -> str:
    path = EXAMPLE / "packages/core/package.json"
    lines = path.read_text().splitlines(keepends=True)
    named = next(index for index, line in enumerate(lines) if '"name"' in line)
    private = lines.pop(named + 1)
    assert '"private"' in private
    lines.insert(named, private)
    return "".join(lines)


DEFERRED = """export const defer = (task: () => void): void => {
	queueMicrotask(task);
};
"""


STARTED = """export const start = (load: () => Promise<void>): void => {
	load();
};
"""


MASKED = """export const masked = (left: number, right: number): number => left & right;
"""


STATEFUL = """let count = 0;

export const bump = (): number => {
	count += 1;
	return count;
};
"""


TIMED = """export const now = (): number => Date.now();
"""


COUNTED = """export class Counter {
	count = 0;
}
"""


LISTED = """export const first = (names: string[]): string | undefined => names[0];
"""


PLAIN_CLASS = """export class Greeter {}
"""


EFFECT_CLASSES = FrozenOrderedDict({
    "packages/shell/src/person.ts": (
        'import { Schema } from "effect";\n\n'
        'export class Person extends Schema.Class<Person>("Person")({\n'
        "\tname: Schema.String,\n"
        "}) {}\n"
    ),
    "packages/shell/src/missing.ts": (
        'import { Data } from "effect";\n\n'
        'export class Missing extends Data.TaggedError("Missing")<{\n'
        "\treadonly path: string;\n"
        "}> {}\n"
    ),
    "packages/shell/src/clock.ts": (
        'import { Context } from "effect";\n\n'
        "export class Clock extends Context.Service<\n"
        "\tClock,\n"
        "\t{ readonly now: number }\n"
        '>()("Clock") {}\n'
    ),
})


NEGATED = """export const negated = (value: boolean): boolean => !value;
"""


BOOLEAN_ASSERTIONS = """import { describe, expect, it } from "@effect/vitest";
import { negated } from "./negated.ts";

describe(negated, () => {
  it("negates false", () => {
    expect.hasAssertions();
    expect(negated(false)).toBe(true);
  });

  it("negates true", () => {
    expect.hasAssertions();
    expect(negated(true)).toBe(false);
  });
});
"""


DOUBLED = """export const doubled = (value: number): number => value + value;
"""


EQUALITY_ASSERTIONS = """import { describe, expect, it } from "@effect/vitest";
import { doubled } from "./doubled.ts";

describe(doubled, () => {
  it("doubles two", () => {
    expect.hasAssertions();
    expect(doubled(2)).toBe(4);
  });

  it("changes two", () => {
    expect.hasAssertions();
    expect(doubled(2)).not.toBe(2);
  });
});
"""


TAGGED = """interface Tagged {
  readonly _tag: string;
}

export const tag = (value: Tagged): string => value._tag;
"""


ADAPTED = """import { Effect } from "effect";

export const adapted = (
  load: (name: string) => Promise<string>,
  name: string,
): Effect.Effect<string, string> =>
  Effect.tryPromise({ catch: () => "unloaded", try: () => load(name) });
"""


COMBINED = """import { Effect } from "effect";

const trimmed = (value: string): Effect.Effect<string> =>
  Effect.map(Effect.succeed(value), (text) => text.trim());

const each = (
  values: ReadonlyArray<string>,
): Effect.Effect<ReadonlyArray<string>> =>
  Effect.forEach(values, (value) => Effect.succeed(value.trim()));

export { each, trimmed };
"""


ENTRY_CALL = """import { Effect } from "effect";

Effect.runSync(Effect.void);
"""


HOOKED = """import type { ReactElement } from "react";
import { useState } from "react";

interface Shown {
	readonly shown: boolean;
}

export const Hooked = (props: Shown): ReactElement | undefined => {
	if (props.shown) {
		const [label] = useState("shown");
		return <p>{label}</p>;
	}
	return undefined;
};
"""


PICTURED = """import type { ReactElement } from "react";

const source = "ada.png";

export const Pictured = (): ReactElement => <img src={source} />;
"""


INDEXED = """import type { ReactElement } from "react";

interface Names {
	readonly names: ReadonlyArray<string>;
}

export const Indexed = (props: Names): ReactElement => (
	<ul>
		{props.names.map((name, index) => (
			<li key={index}>{name}</li>
		))}
	</ul>
);
"""


PRESSED = """import type { ReactElement } from "react";

interface Presses {
	readonly onPress: () => void;
}

export const Pressed = (props: Presses): ReactElement => {
	const press = (): void => {
		props.onPress();
	};
	return <button onClick={press} type="button" />;
};
"""


FLOATING = """import { Console } from "effect";

export const start = (): void => {
  Console.log("started");
};
"""


MISTYPED = """export const count: number = "one";
"""


RETURNED = """export const returned = async (
	load: () => Promise<number>,
): Promise<number> => load();
"""


OWNED = """import { Data } from "effect";

class Missing extends Data.TaggedError("Missing")<{
	readonly path: string;
}> {}

export const owned = (value: unknown): boolean => value instanceof Missing;
"""


TESTED = """import { greet } from "./index.ts";
import { expect, {name} } from "{module}";

{name}("greets", () => {
	expect(greet({ name: "Ada" })).toBe("Hello, Ada");
});
"""


EXTENDING = """import standard from "#standards/oxlint";

const config = {
	extends: [standard],
	rules: {rules},
} as const;

export default config;
"""


LAYERS = FrozenList(("core", "shell", "ui"))


AWAITED = """export const awaited = async (load: () => Promise<string>): Promise<string> => {
	const loaded = await load();
	return loaded;
};
"""


PROMISED = """export const promised = (value: string): Promise<string> =>
	new Promise((resolve) => {
		resolve(value);
	});
"""


CHAINED = """export const chained = (load: () => Promise<string>): Promise<string> =>
	load().then((loaded) => loaded.trim());
"""


THROWN = """export const thrown = (reason: string): never => {
	throw new Error(reason);
};
"""


TRIED = """export const tried = (run: () => string, fallback: string): string => {
	try {
		return run();
	} catch {
		return fallback;
	}
};
"""


PARSED = """export const parsed = (text: string): boolean =>
	typeof JSON.parse(text) === "string";
"""


LOGGED = """export const logged = (text: string): void => {
	console.log(text);
};
"""


BANS = FrozenOrderedDict({
    "awaited": ("oxc(no-async-await)", AWAITED),
    "promised": ("promise(avoid-new)", PROMISED),
    "chained": ("eslint(no-restricted-properties)", CHAINED),
    "thrown": ("standards(no-throw)", THROWN),
    "tried": ("standards(no-try)", TRIED),
    "parsed": ("standards(no-untyped-json)", PARSED),
    "dated": ("eslint(no-restricted-globals)", TIMED),
    "rolled": (
        "eslint(no-restricted-properties)",
        "export const rolled = (): number => Math.random();\n",
    ),
    "identified": (
        "eslint(no-restricted-globals)",
        "export const identified = (): string => crypto.randomUUID();\n",
    ),
    "timed": (
        "eslint(no-restricted-globals)",
        "export const timed = (): number => performance.now();\n",
    ),
    "logged": ("eslint(no-console)", LOGGED),
})


EFFECTFUL = """import { Clock, Effect, Random } from "effect";

const loaded = (load: () => Promise<string>): Effect.Effect<string, string> =>
	Effect.tryPromise({ catch: () => "unloaded", try: load });
const stamped: Effect.Effect<number> = Clock.currentTimeMillis;
const rolled: Effect.Effect<number> = Random.next;

export { loaded, rolled, stamped };
"""


NODE_IMPORTS = FrozenOrderedDict({
    "packages/core/src/read.ts": (
        'import { readFileSync } from "node:fs";\n\n'
        "export const read = (path: string): string =>"
        ' readFileSync(path, "utf8");\n'
    ),
    "paths.config.ts": (
        'import { join } from "node:path";\n\n'
        'export default join("packages", "core");\n'
    ),
    "packages/core/src/tested.test.ts": TESTED.replace("{name}", "it").replace(
        "{module}", "node:test"
    ),
})


def importing(module: str) -> str:
    return f'import {{ greet }} from "{module}";\n\nexport const greeting = greet;\n'


CROSSINGS = FrozenOrderedDict({
    "packages/core/src/crossing.ts": "@fixture/shell",
    "packages/ui/src/crossing.ts": "@fixture/shell",
    "packages/shell/src/crossing.ts": "@fixture/ui",
})


PROJECT_IMPORTS = """import standard from "#standards/oxlint";

export default {
	extends: [standard],
	overrides: [
		{
			files: ["**/packages/core/src/per-file.ts"],
			rules: {
				"no-restricted-imports": [
					"warn",
					{ paths: ["./index.ts"] },
				],
			},
		},
	],
	rules: {
		"no-restricted-imports": [
			"error",
			{
				paths: ["./index.ts"],
				patterns: [{ group: ["./private-*"] }],
			},
		],
	},
} as const;
"""


EFFECT_MODULE = """import { succeed } from "effect/Effect";

export const one = succeed(1);
"""


HASHED = """import { empty } from "effect/HashMap";

export const none = empty<string, number>();
"""


REACTED = """import { version } from "react";

export const reactVersion: string = version;
"""


SUBPATH = """import { greet } from "{module}";

export const {name} = (name: string): string => greet(name);
"""


EXPORTED = '"exports": "./src/index.ts",\n'


IMPORTS = """  "imports": {
    "#greet": "./src/internal/greet.ts",
    "#internal/*": "./src/internal/*"
  },
"""


def component(name: str, imports: str, body: str) -> str:
    return (
        'import type { ReactElement } from "react";\n'
        f"{imports}\n"
        f"export const {name} = (): ReactElement => {body};\n"
    )


EFFECTED = """import type { ReactElement } from "react";
import { {hook} } from "react";

interface Shown {
	readonly onShow: () => void;
}

export const {name} = ({ onShow }: Shown): ReactElement => {
	{hook}(() => {
		onShow();
	}, [onShow]);
	return <p />;
};
"""


UI_BANS = FrozenOrderedDict({
    "packages/ui/src/effected.tsx": (
        "eslint(no-restricted-imports)",
        EFFECTED.replace("{hook}", "useEffect").replace("{name}", "Effected"),
    ),
    "packages/ui/src/laid.tsx": (
        "eslint(no-restricted-imports)",
        EFFECTED.replace("{hook}", "useLayoutEffect").replace("{name}", "Laid"),
    ),
    "packages/ui/src/windowed.tsx": (
        "eslint(no-restricted-globals)",
        component("Windowed", "", "<p>{window.name}</p>"),
    ),
    "packages/ui/src/documented.tsx": (
        "eslint(no-restricted-globals)",
        component("Documented", "", "<p>{document.title}</p>"),
    ),
    "packages/ui/src/stored.tsx": (
        "eslint(no-restricted-globals)",
        component("Stored", "", '<p>{localStorage.getItem("name")}</p>'),
    ),
    "packages/ui/src/reached.tsx": (
        "eslint(no-restricted-properties)",
        component("Reached", "", "<p>{globalThis.document.title}</p>"),
    ),
})


TOGGLED = """import { useCallback, useState } from "react";
import { AsyncResult } from "effect/reactivity";
import type { ReactElement } from "react";
import { greeting } from "./greeting.ts";
import { useAtomValue } from "@effect/atom-react";

export const Toggled = (): ReactElement => {
	const [hidden, setHidden] = useState(false);
	const hide = useCallback(() => {
		setHidden(true);
	}, []);
	return (
		<button hidden={hidden} onClick={hide} type="button">
			{AsyncResult.getOrElse(useAtomValue(greeting), () => "")}
		</button>
	);
};
"""


SPELLED = """{imported}
import type { ReactElement } from "react";

interface Shown {
	readonly onShow: () => void;
}

export const {name} = ({ onShow }: Shown): ReactElement => {
	React.{hook}(() => {
		onShow();
	}, [onShow]);
	return <p />;
};
"""


SPELLED_HOOKS = FrozenOrderedDict({
    "packages/ui/src/defaulted.tsx": SPELLED
    .replace("{imported}", 'import React from "react";')
    .replace("{name}", "Defaulted")
    .replace("{hook}", "useEffect"),
    "packages/ui/src/spaced.tsx": SPELLED
    .replace("{imported}", 'import * as React from "react";')
    .replace("{name}", "Spaced")
    .replace("{hook}", "useLayoutEffect"),
    "packages/ui/src/renamed.tsx": SPELLED
    .replace("{imported}", 'import ReactAlias from "react";')
    .replace("React.{hook}", "ReactAlias.useEffect")
    .replace("{name}", "Renamed"),
    "packages/ui/src/namespaced.tsx": SPELLED
    .replace("{imported}", 'import * as ReactAlias from "react";')
    .replace("React.{hook}", 'ReactAlias["useLayoutEffect"]')
    .replace("{name}", "Namespaced"),
})


ALLOWED_REACT = """import ReactAlias from "react";

export const fragment = ReactAlias.Fragment;
"""


SHADOWED_REACT = """import React from "react";

interface Local {
  readonly useEffect: string;
}

export const fragment = React.Fragment;
export const label = (React: Local): string => React.useEffect;
"""


EVERYWHERE = FrozenOrderedDict({
    "fetched.ts": (
        "eslint(no-restricted-globals)",
        'export const fetched = (): Promise<Response> => fetch("/");\n',
    ),
    "waited.ts": (
        "eslint(no-restricted-globals)",
        "export const waited: string = typeof setTimeout;\n",
    ),
    "argued.ts": (
        "eslint(no-restricted-globals)",
        "export const argued = (): string => process.title;\n",
    ),
    "reached.ts": (
        "eslint(no-restricted-properties)",
        'export const reached = (): Promise<Response> =>\n\tglobalThis.fetch("/");\n',
    ),
    "stamped.ts": (
        "eslint(no-restricted-properties)",
        "export const stamped = (): number => globalThis.Date.now();\n",
    ),
})


TITLED = """export const titled = (): string =>
	`${document.title} ${window.name} ${localStorage.length}`;
"""


ROUTED = """export const route = (path: string, verbose: boolean): string => {
	if (path === "") {
		return "root";
	}
	return verbose && path.length > 1 ? path : "short";
};
"""


BADGED = """import { Option } from "effect";
import type { ReactElement } from "react";

interface Counted {
	readonly count: number;
	readonly label: Option.Option<string>;
}

export const Badge = (props: Counted): ReactElement => (
	<p>
		{props.count > 0 ? <b>{props.count}</b> : <i>none</i>}
		{props.count > 9 && <span>many</span>}
		{Option.match(props.label, { onNone: () => "", onSome: (label) => label })}
	</p>
);
"""


THICK = FrozenOrderedDict({
    "packages/shell/src/route.ts": ROUTED,
    "packages/ui/src/badge.tsx": BADGED,
})


def shell_exceptions(*paths: str) -> str:
    return "".join(
        f'[[exception]]\npath = "{path}"\nrule = "shell"\nreason = "a fixture"\n'
        for path in paths
    )


def branching(name: str, count: int) -> str:
    return "".join(
        f"export const {name}{index} = (value: number): number =>\n\tvalue > {index} ? (value > {index + 1} ? 1 : 2) : 3;\n"
        for index in range(count)
    )


SHARED = FrozenOrderedDict({
    "packages/core/src/branches.ts": branching("core", 7),
    "packages/shell/src/branches.ts": branching("shell", 2),
    "packages/ui/src/branches.ts": branching("ui", 1),
})


RUN_AGAIN = """import { Effect } from "effect";
import { NodeRuntime } from "@effect/platform-node";

NodeRuntime.runMain(Effect.void);
"""


MOUNT_AGAIN = """import { RegistryProvider } from "@effect/atom-react";
import { Welcome } from "./welcome.tsx";
import { createRoot } from "react-dom/client";

createRoot(document.body).render(
\t<RegistryProvider>
\t\t<Welcome />
\t</RegistryProvider>,
);
"""


UNDATA = FrozenOrderedDict({
    "packages/core/src/payload.ts": (
        "export interface Payload {\n"
        "\treadonly bytes: Uint8Array;\n"
        "\treadonly cause: Error;\n"
        "}\n"
    ),
    "packages/core/src/callback.ts": (
        "export const applied = (f: (n: number) => number): number => f(1);\n"
    ),
    "packages/core/src/promised.ts": (
        "export const promised = (): Promise<number> => Promise.resolve(1);\n"
    ),
    "packages/core/src/effect.ts": (
        'import { Effect } from "effect";\n\n'
        "export const one = (): Effect.Effect<number> => Effect.succeed(1);\n"
    ),
    "packages/core/src/iterated.ts": (
        "export const counted = (values: Iterable<number>): number =>\n"
        "\t[...values].length;\n"
    ),
    "packages/core/src/runner.ts": (
        "class Runner {\n"
        "\trun(): number {\n"
        "\t\treturn 1;\n"
        "\t}\n"
        "}\n\n"
        "type Ran = Runner;\n\n"
        "export const runner = (ran: Ran): Ran => ran;\n"
    ),
})


def api_exceptions(*paths: str) -> str:
    return "".join(
        f'[[exception]]\npath = "{path}"\nrule = "api"\nreason = "a fixture"\n'
        for path in paths
    )


def behaviour(
    name: str, unit: str, files: Mapping[str, str], removed: Sequence[str] = ()
) -> tuple[str, Case]:
    return name, Case(
        unit,
        unit,
        FrozenOrderedDict(files),
        recorded=recorded(RECORDED, name),
        record=name,
        removed=FrozenList(removed),
    )


def exception(path: str, rule: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "exceptions.toml": entry(path, rule, "a fixture")
    })


def extending(rules: str) -> FrozenOrderedDict[str, str]:
    return FrozenOrderedDict({
        "oxlint.config.ts": EXTENDING.replace("{rules}", rules)
    })


def unused_package() -> str:
    manifest = decode_json(
        (EXAMPLE / "package.json").read_text(), dict[str, JsonValue]
    )
    dependencies = required(manifest, "devDependencies")
    assert isinstance(dependencies, dict)
    return json.dumps({
        **manifest,
        "devDependencies": {**dependencies, "picocolors": "1.1.1"},
    })


KINDS_OF_RULE = FrozenList((
    (
        "packages/core/src/deferred.ts",
        "eslint(no-restricted-globals)",
        DEFERRED,
    ),
    (
        "packages/core/src/started.ts",
        "typescript(no-floating-promises)",
        STARTED,
    ),
    ("packages/core/src/masked.ts", "eslint(no-bitwise)", MASKED),
))
STANDARDS_RULES = FrozenList((
    ("packages/core/src/stateful.ts", "standards(no-module-state)", STATEFUL),
    ("packages/core/src/counted.ts", "standards(readonly-members)", COUNTED),
    ("packages/core/src/listed.ts", "standards(readonly-types)", LISTED),
    ("packages/core/src/timed.ts", "eslint(no-restricted-globals)", TIMED),
))
REACT_PLUGINS = FrozenList((
    ("packages/core/src/hooked.tsx", "react-hooks(rules-of-hooks)", HOOKED),
    ("packages/core/src/pictured.tsx", "jsx-a11y(alt-text)", PICTURED),
    ("packages/core/src/indexed.tsx", "react(no-array-index-key)", INDEXED),
    (
        "packages/core/src/pressed.tsx",
        "react-perf(jsx-no-new-function-as-prop)",
        PRESSED,
    ),
))
PLAIN = "packages/shell/src/greeter.ts"
TAGGED_PATH = "packages/core/src/tagged.ts"
PRIVATE_PATH = "packages/core/src/private.ts"
TEST_CALLS = FrozenList((
    "packages/shell/src/entry.test.ts",
    "packages/shell/test/entry.ts",
))
EXCEPTED = "packages/core/src/excepted.ts"
UNEXCEPTED = "packages/core/src/unexcepted.ts"
TESTED_PATH = "packages/core/src/tested.test.ts"
HOOKED_PATH = "packages/core/src/hooked.tsx"
BANNED = FrozenOrderedDict(
    (f"packages/{layer}/src/{name}.ts", (rule, text))
    for layer in LAYERS
    for name, (rule, text) in BANS.items()
)
EFFECTFUL_PATHS = FrozenList(
    f"packages/{layer}/src/effectful.ts" for layer in ("shell", "ui")
)
READ = "packages/core/src/read.ts"
FOLDER = "packages/core/src"
ALLOWED_IMPORT = f"{FOLDER}/allowed.ts"
TOGGLED_PATH = "packages/ui/src/toggled.tsx"
ALLOWED_PATH = "packages/ui/src/allowed.ts"
SHADOWED_PATH = "packages/ui/src/shadowed.ts"
OUTSIDE_UI = "packages/shell/src/member.tsx"
UI_EVERYWHERE = FrozenOrderedDict(
    (f"packages/{layer}/src/{name}", found)
    for layer in ("core", "ui")
    for name, found in EVERYWHERE.items()
)
TITLED_PATHS = FrozenList(
    f"packages/{layer}/src/titled.ts" for layer in ("core", "shell")
)
MAIN = "packages/ui/src/main.tsx"
EMPTY_PROVIDER = """import { RegistryProvider as Provider } from "@effect/atom-react";
import { createRoot as mount } from "react-dom/client";

mount(globalThis.document.body).render(<Provider />);
"""
MOUNT_DOCUMENT = FrozenOrderedDict({
    MAIN: MOUNT_AGAIN.replace(
        "document.body", "Date.now() ? document.body : globalThis.document.body"
    )
    + "\nexport const size = globalThis.localStorage.length;\n",
    "packages/ui/src/other.ts": (
        "export const body = document.body ?? globalThis.document.body;\n"
    ),
})
CREATE_ELEMENT = """import { RegistryProvider as Provider } from "@effect/atom-react";
import { Welcome } from "./welcome.tsx";
import { createElement as element } from "react";
import { createRoot as mount } from "react-dom/client";

mount(globalThis.document.body).render(element(Provider, {}, element(Welcome)));
"""
INDEXED_SOURCE = "packages/core/src/indexed.ts"
COMPILER_OPTIONS = FrozenOrderedDict({
    "tsconfig.json": """{
  // The project compiler option is overridden by the standard's config.
  "extends": "./tsconfig.base.json",
  "compilerOptions": { "strict": true, "noUncheckedIndexedAccess": false },
  "include": ["packages/*/src", "packages/*/main.ts"],
}
""",
    **extending('{ "typescript/no-unnecessary-condition": "error" }'),
    INDEXED_SOURCE: """const present = (values: ReadonlyArray<string>, index: number): boolean =>
  values[index] !== undefined;
const first = (values: ReadonlyArray<string>, index: number): string => values[index];
export { first, present };
""",
    "packages/shell/src/floating.ts": FLOATING,
})
SHARED_SOURCE = "packages/core/shared/values.ts"
SEPARATE_SOURCE = "packages/core/separate/indexed.ts"
ROOT_MEMBERS = FrozenOrderedDict({
    "tsconfig.json": """{
  "extends": "./tsconfig.base.json",
  "compilerOptions": {
    "strict": true,
    "paths": { "#values": ["./packages/core/shared/values.ts"] }
  },
  "include": ["packages/*/src", "packages/*/main.ts"]
}
""",
    "packages/core/tsconfig.json": """{
  "extends": "../../tsconfig.json",
  "compilerOptions": { "noUncheckedIndexedAccess": false },
  "include": ["src", "shared", "separate"]
}
""",
    **extending('{ "typescript/no-unnecessary-condition": "error" }'),
    "packages/core/src/tsconfig.json": (
        '{"extends":"../tsconfig.json", "include":["."]}'
    ),
    SHARED_SOURCE: """type Values = ReadonlyArray<string>;

const shared = (values: Values, index: number): boolean =>
  values[index] !== undefined;

export type { Values };
export { shared };
""",
    INDEXED_SOURCE: """import type { Values } from "#values";

const present = (values: Values, index: number): boolean =>
  values[index] !== undefined;
const first = (values: Values, index: number): string => values[index];

export { first, present };
""",
    SEPARATE_SOURCE: """import type { Values } from "#values";

export const present = (values: Values, index: number): boolean =>
  values[index] !== undefined;
""",
})
UNTYPED = "packages/core/src/raw.ts"
UNTYPED_CJS = "packages/core/src/raw.cjs"
PURITY = "packages/core/src/purity.ts"
CLEAN = 'export const version = "42";\n'
LOCAL_ROOT = "packages/core/src"
LOCAL_PATHS = FrozenList(("selected.ts", "ordinary.ts", "ignored.ts"))
LOCAL_PLUGINS = FrozenOrderedDict({
    "oxlint.config.ts": """import { config } from "./lint-settings.mjs";
export default config;
""",
    "lint-settings.mjs": """import policy from "#standards/oxlint";
export const config = {
  extends: [policy],
  jsPlugins: ["./local-lint.mjs"],
  overrides: [{
    files: ["packages/core/src/selected.ts", "packages/core/src/ignored.ts"],
    rules: { "local/report": "error" },
  }],
  ignorePatterns: ["packages/core/src/ignored.ts"],
};
""",
    "local-lint.mjs": """export default {
  meta: { name: "local" },
  rules: {
    report: {
      create: (context) => ({
        Program: (node) => context.report({ node, message: "Local lint rule ran." }),
      }),
    },
  },
};
""",
    **{
        f"{LOCAL_ROOT}/{path}": "export const visible = true;\n"
        for path in LOCAL_PATHS
    },
})
FLAGS = "src/flags.mjs"
UI_EXTRA = "packages/ui/src/extra.ts"
OVERRIDDEN = """import shared from "#standards/oxlint";

export default {
  extends: [shared],
  overrides: [
    { files: ["packages/ui/src/extra.ts"], rules: {
      "no-restricted-globals": ["error", { message: "Old project ban.", name: "console" }],
    } },
    { files: ["packages/ui/src/extra.ts"], rules: {
      "no-restricted-globals": ["error", { message: "Current project ban.", name: "console" }],
      "no-restricted-properties": ["error", {
        message: "Project property ban.", object: "globalThis", property: "console",
      }],
    } },
  ],
};
"""
BROWSER_GLOBAL = "lint/eslint/no-restricted-globals"
MISSING_PLUGIN = """import shared from "#standards/oxlint";

export default {
  extends: [shared],
  jsPlugins: ["./missing-plugin.mjs"],
  rules: { "no-bitwise": "warn" },
};
"""
TABBED_PATH = "packages/core/src/tabbed.ts"
CORE_MANIFEST = "packages/core/package.json"
MISTYPED_PATH = "packages/core/src/mistyped.ts"
FLOATING_PATH = "packages/shell/src/floating.ts"
SHELL_MAIN = "packages/shell/main.ts"
UI_AGAIN = "packages/ui/src/again.tsx"


BEHAVIOURS = FrozenOrderedDict((
    behaviour(
        "only-a-test-imports", "unused", casing("upper", "upper(greeting.name)")
    ),
    behaviour(
        "an-entry-imports",
        "unused",
        casing("lower, upper", "lower(upper(greeting.name))"),
    ),
    behaviour("helper-unimported", "unused-tests", HELPER),
    behaviour(
        "helper-excepted",
        "unused-tests",
        {**HELPER, **exception("packages/core/test/**", "unused")},
    ),
    behaviour("unlisted-binary", "unused-tests", piped("package.json")),
    behaviour(
        "binary-excepted",
        "unused-tests",
        {
            **piped("package.json"),
            **named_exception("package.json", '["wasm-pack"]'),
        },
    ),
    behaviour(
        "stale-name",
        "unused-tests",
        {
            **piped(CORE_MANIFEST),
            **named_exception(CORE_MANIFEST, '["wasm-pack", "cargo"]'),
        },
    ),
    behaviour("fallback-stryker", "unused-tests", {}, ("stryker.config.json",)),
    behaviour(
        "fallback-stryker-unused",
        "unused-tests",
        {"package.json": unused_package()},
        ("stryker.config.json",),
    ),
    behaviour(
        "helper-imported",
        "unused",
        {**HELPER, "packages/core/src/named.test.ts": NAMED},
    ),
    behaviour("default-entry", "unused", CLI),
    behaviour(
        "declared-entry",
        "unused",
        {
            **CLI,
            "knip.json": json.dumps({
                **decode_json(KNIP, KnipFields),
                "entry": ["src/cli.ts!"],
            }),
        },
    ),
    behaviour(
        "exports-pattern",
        "unused",
        {
            CORE_MANIFEST: exporting_every_source(),
            "packages/core/src/casing.ts": CASING,
            "packages/core/src/casing.test.ts": CASED,
        },
    ),
    behaviour(
        "unimported-vue",
        "unused",
        {
            "packages/ui/package.json": depending_on_vue(),
            "packages/ui/src/Dead.vue": "<template><p>dead</p></template>\n",
        },
    ),
    behaviour("generated-excepted", "unused", GENERATED),
    behaviour(
        "dev-dependency",
        "unused",
        {"packages/ui/package.json": with_unused_dev_dependency()},
    ),
    behaviour(
        "dev-dependency-tests",
        "unused-tests",
        {"packages/ui/package.json": with_unused_dev_dependency()},
    ),
    behaviour(
        "stale-unused-exception",
        "unused-tests",
        exception("packages/core/src/index.ts", "unused"),
    ),
    behaviour("misformatted-ts", "format", {TABBED_PATH: TABBED}),
    behaviour(
        "unsorted-package-json", "format", {CORE_MANIFEST: unsorted_package()}
    ),
    behaviour(
        "kinds-of-rule", "lint", {path: text for path, _, text in KINDS_OF_RULE}
    ),
    behaviour(
        "standards-rules",
        "lint",
        {path: text for path, _, text in STANDARDS_RULES},
    ),
    behaviour("plain-class", "lint", {PLAIN: PLAIN_CLASS, **EFFECT_CLASSES}),
    behaviour(
        "strict-booleans",
        "lint",
        {
            "packages/core/src/negated.ts": NEGATED,
            "packages/core/src/negated.test.ts": BOOLEAN_ASSERTIONS,
        },
    ),
    behaviour(
        "loose-booleans",
        "lint",
        {
            "packages/core/src/negated.ts": NEGATED,
            "packages/core/src/negated.test.ts": BOOLEAN_ASSERTIONS.replace(
                "toBe(true)", "toBeTruthy()"
            ).replace("toBe(false)", "toBeFalsy()"),
        },
    ),
    behaviour(
        "shown-values",
        "lint",
        {
            "packages/core/src/doubled.ts": DOUBLED,
            "packages/core/src/doubled.test.ts": EQUALITY_ASSERTIONS,
        },
    ),
    behaviour(
        "hidden-values",
        "lint",
        {
            "packages/core/src/doubled.ts": DOUBLED,
            "packages/core/src/doubled.test.ts": EQUALITY_ASSERTIONS.replace(
                "expect(doubled(2)).toBe(4)",
                "expect(doubled(2) === 4).toBe(true)",
            ).replace(
                "expect(doubled(2)).not.toBe(2)",
                "expect(doubled(2) !== 2).toBe(true)",
            ),
        },
    ),
    behaviour(
        "leading-underscore",
        "lint",
        {TAGGED_PATH: TAGGED, PRIVATE_PATH: TAGGED.replace("_tag", "_private")},
    ),
    behaviour(
        "effect-adapters",
        "lint",
        {
            "packages/shell/src/adapted.ts": ADAPTED,
            "packages/shell/src/combined.ts": COMBINED,
            "packages/shell/src/entry.ts": ENTRY_CALL,
        },
    ),
    behaviour("test-hooks", "lint", dict.fromkeys(TEST_CALLS, ENTRY_CALL)),
    behaviour(
        "react-plugins", "lint", {path: text for path, _, text in REACT_PLUGINS}
    ),
    behaviour("floating-effect", "types", {FLOATING_PATH: FLOATING}),
    behaviour("plain-type-error", "types", {MISTYPED_PATH: MISTYPED}),
    behaviour("compiler-options-lint", "lint", COMPILER_OPTIONS),
    behaviour("compiler-options-types", "types", COMPILER_OPTIONS),
    behaviour("root-members-lint", "lint", ROOT_MEMBERS),
    behaviour("root-members-types", "types", ROOT_MEMBERS),
    behaviour("async-ban", "lint", {"packages/core/src/returned.ts": RETURNED}),
    *(
        behaviour(
            f"excepted-{kind}",
            "lint",
            {**exception(EXCEPTED, rule), EXCEPTED: text, UNEXCEPTED: text},
        )
        for kind, rule, text in (
            ("plugin", "lint/eslint/no-bitwise", MASKED),
            ("scoped-plugin", "lint/@nkzw/no-instanceof", OWNED),
        )
    ),
    *(
        behaviour(
            f"test-on-{name}",
            "lint",
            {
                TESTED_PATH: TESTED.replace("{name}", name).replace(
                    "{module}", module
                )
            },
        )
        for name, module in (("test", "@effect/vitest"), ("it", "node:test"))
    ),
    *(
        behaviour(f"drift-{name}", "exceptions", {"oxlint.config.ts": config})
        for name, config in (
            (
                "rule-off",
                EXTENDING.replace("{rules}", '{ "no-bitwise": "off" }'),
            ),
            (
                "not-extending",
                'export default { rules: { "no-bitwise": "error" } };\n',
            ),
            (
                "mentions-standard",
                """import standard from "#standards/oxlint";
const different = { extends: [standard] };
export default { rules: different.extends[0].rules };
""",
            ),
            (
                "untyped-json-off",
                EXTENDING.replace(
                    "{rules}", '{ "standards/no-untyped-json": "off" }'
                ),
            ),
            (
                "unknown-severity",
                EXTENDING.replace("{rules}", '{ "no-bitwise": "mistyped" }'),
            ),
        )
    ),
    behaviour(
        "extra-rule-drift",
        "exceptions",
        extending('{ "no-unreachable-loop": "error" }'),
    ),
    behaviour(
        "extra-rule-lint",
        "lint",
        extending('{ "no-unreachable-loop": "error" }'),
    ),
    behaviour(
        "oxlint-named-exception",
        "lint",
        {
            **exception(HOOKED_PATH, "lint/react-hooks/rules-of-hooks"),
            HOOKED_PATH: HOOKED,
        },
    ),
    behaviour(
        "bans", "lint", {path: text for path, (_, text) in BANNED.items()}
    ),
    behaviour("effectful", "lint", dict.fromkeys(EFFECTFUL_PATHS, EFFECTFUL)),
    behaviour("node-imports", "lint", NODE_IMPORTS),
    behaviour(
        "purity-not-node",
        "lint",
        {
            READ: required(NODE_IMPORTS, READ).replace("node:fs", "fs"),
            **exception(READ, "purity:fs"),
        },
    ),
    behaviour(
        "crossings",
        "lint",
        {path: importing(module) for path, module in CROSSINGS.items()},
    ),
    behaviour(
        "local-imports",
        "lint",
        {
            "crossing.ts": (
                'import { shellValue } from "./packages/shell/src/boundary.ts";\n'
                "\nexport const value = shellValue + shellValue;\n"
            ),
            "redundant.ts": (
                'import { shellValue } from "././packages/shell/src/boundary.ts";\n'
                "\nexport const value = shellValue + shellValue;\n"
            ),
            "parent.ts": (
                'import { shellValue } from "./packages/core/../shell/src/boundary.ts";\n'
                "\nexport const value = shellValue + shellValue;\n"
            ),
            "allowed.ts": (
                'import { contract } from "./packages/shell/contract/src/index.ts";\n'
                "\nexport const value = contract + contract;\n"
            ),
            "packages/shell/src/boundary.ts": 'export const shellValue = "shell";\n',
            "packages/shell/contract/package.json": (
                '{"name":"@fixture/contract","type":"module","standards":{"layer":"core"}}\n'
            ),
            "packages/shell/contract/src/index.ts": 'export const contract = "core";\n',
        },
    ),
    behaviour(
        "consumer-restrictions",
        "lint",
        {
            "oxlint.config.ts": PROJECT_IMPORTS,
            f"{FOLDER}/path.ts": importing("./index.ts"),
            f"{FOLDER}/pattern.ts": importing("./private-greeting.ts"),
            f"{FOLDER}/private-greeting.ts": importing("./index.ts"),
            f"{FOLDER}/per-file.ts": importing("./index.ts"),
            f"{FOLDER}/crossing.ts": importing("@fixture/shell"),
            ALLOWED_IMPORT: importing("./index.ts")
            + 'import "@fixture/shell";\n',
            **exception(ALLOWED_IMPORT, "lint/eslint/no-restricted-imports"),
        },
    ),
    behaviour(
        "core-allowlist",
        "lint",
        {
            **exception(EXCEPTED, "purity:react"),
            "packages/core/src/effectful.ts": EFFECT_MODULE,
            "packages/core/src/hashed.ts": HASHED,
            EXCEPTED: REACTED,
            UNEXCEPTED: REACTED,
        },
    ),
    behaviour(
        "own-subpaths",
        "lint",
        {
            CORE_MANIFEST: (EXAMPLE / CORE_MANIFEST)
            .read_text()
            .replace(EXPORTED, EXPORTED + IMPORTS),
            "packages/core/src/internal/greet.ts": (
                "export const greet = (name: string): string => `Hi, ${name}`;\n"
            ),
            "packages/core/src/named.ts": SUBPATH.replace(
                "{module}", "#greet"
            ).replace("{name}", "named"),
            "packages/core/src/subpath.ts": SUBPATH.replace(
                "{module}", "#internal/greet.ts"
            ).replace("{name}", "subpath"),
        },
    ),
    behaviour(
        "ui-bans",
        "lint",
        {
            TOGGLED_PATH: TOGGLED,
            **{path: text for path, (_, text) in UI_BANS.items()},
        },
    ),
    behaviour("spelled-hooks", "lint", SPELLED_HOOKS),
    behaviour(
        "allowed-react",
        "lint",
        {
            ALLOWED_PATH: ALLOWED_REACT,
            SHADOWED_PATH: SHADOWED_REACT,
            OUTSIDE_UI: required(
                SPELLED_HOOKS, "packages/ui/src/defaulted.tsx"
            ),
        },
    ),
    behaviour(
        "ui-everywhere",
        "lint",
        {path: text for path, (_, text) in UI_EVERYWHERE.items()},
    ),
    behaviour(
        "titled",
        "lint",
        {
            **dict.fromkeys(TITLED_PATHS, TITLED),
            "packages/shell/src/hooked.ts": 'export { useEffect } from "react";\n',
        },
    ),
    behaviour("thick", "shell", THICK),
    behaviour(
        "thick-excepted",
        "shell",
        {**THICK, "exceptions.toml": shell_exceptions(*THICK)},
    ),
    behaviour("shared-shell", "shell", SHARED),
    behaviour("shared", "shell-share", SHARED),
    behaviour(
        "shared-excepted",
        "shell-share",
        {**SHARED, "exceptions.toml": shell_exceptions("package.json")},
    ),
    behaviour(
        "run-main-again", "entry", {"packages/shell/again.ts": RUN_AGAIN}
    ),
    behaviour("create-root-again", "entry", {UI_AGAIN: MOUNT_AGAIN}),
    behaviour("no-run-main", "entry", {SHELL_MAIN: "export {};\n"}),
    behaviour("no-create-root", "entry", {MAIN: "export {};\n"}),
    behaviour(
        "same-line-starts",
        "entry",
        {
            SHELL_MAIN: RUN_AGAIN.rstrip()
            + " NodeRuntime.runMain(Effect.void);\n"
        },
    ),
    behaviour(
        "shell-library",
        "entry",
        {
            SHELL_MAIN: "export {};\n",
            "packages/shell/package.json": (
                '{"name": "@fixture/shell", "type": "module", '
                '"standards": {"layer": "shell", "library": true}}\n'
            ),
        },
    ),
    behaviour(
        "no-provider",
        "entry",
        {
            MAIN: MOUNT_AGAIN.replace("<RegistryProvider>", "<>").replace(
                "</RegistryProvider>", "</>"
            )
        },
    ),
    behaviour("empty-provider-entry", "entry", {MAIN: EMPTY_PROVIDER}),
    behaviour("empty-provider-lint", "lint", {MAIN: EMPTY_PROVIDER}),
    behaviour("mount-document-entry", "entry", MOUNT_DOCUMENT),
    behaviour("mount-document-lint", "lint", MOUNT_DOCUMENT),
    behaviour("create-element-entry", "entry", {MAIN: CREATE_ELEMENT}),
    behaviour("create-element-lint", "lint", {MAIN: CREATE_ELEMENT}),
    behaviour("undata", "api", UNDATA),
    behaviour(
        "undata-excepted",
        "api",
        {**UNDATA, "exceptions.toml": api_exceptions(*UNDATA)},
    ),
    behaviour(
        "untyped-json",
        "lint",
        {
            UNTYPED: (
                "export const decode = (response: Response) => response.json();\n"
            ),
            UNTYPED_CJS: (
                "const { parse } = globalThis.JSON;\nmodule.exports = parse;\n"
            ),
        },
        ("tsconfig.json",),
    ),
    behaviour(
        "purity-live",
        "lint",
        {PURITY: REACTED, **exception(PURITY, "purity:react")},
    ),
    behaviour(
        "purity-stale",
        "lint",
        {PURITY: CLEAN, **exception(PURITY, "purity:react")},
    ),
    behaviour("purity-fixed", "lint", {PURITY: CLEAN}),
    behaviour("local-plugins-lint", "lint", LOCAL_PLUGINS),
    behaviour("local-plugins-drift", "exceptions", LOCAL_PLUGINS),
    behaviour(
        "unused-disable",
        "lint",
        {
            "oxlint.config.ts": (
                'import shared from "#standards/oxlint";\n'
                'export default { extends: [shared], options: { reportUnusedDisableDirectives: "off" } };\n'
            ),
            "packages/core/src/stale.ts": (
                "// oxlint-disable-next-line no-bitwise\nexport const visible = true;\n"
            ),
        },
    ),
    behaviour(
        "untyped-audit",
        "lint",
        {
            ".gitignore": "node_modules/\n",
            ".oxlintrc.json": '{"rules":{"no-bitwise":"unknown"}}',
            FLAGS: "export const flags = (left, right) => left | right;\n",
            **exception(FLAGS, "lint/eslint/no-bitwise"),
        },
        tuple(path for path in BASELINE if path != ".gitignore"),
    ),
    behaviour(
        "project-override",
        "lint",
        {
            UI_EXTRA: (
                "export const read = (): string => "
                "console.constructor.name + document.title + "
                "globalThis.console.constructor.name;\n"
            ),
            "oxlint.config.ts": OVERRIDDEN,
        },
    ),
    behaviour(
        "browser-global-live",
        "lint",
        {
            UI_EXTRA: "export const title = (): string => document.title;\n",
            **exception(UI_EXTRA, BROWSER_GLOBAL),
        },
    ),
    behaviour(
        "browser-global-stale",
        "lint",
        {
            UI_EXTRA: 'export const title = (): string => "Fixture";\n',
            **exception(UI_EXTRA, BROWSER_GLOBAL),
        },
    ),
    behaviour(
        "missing-plugin",
        "exceptions",
        {
            "oxlint.config.ts": MISSING_PLUGIN,
            **exception("oxlint.config.ts", "drift:rules.eslint/no-bitwise"),
        },
    ),
))
