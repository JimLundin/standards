import { Effect } from "effect";
import { Welcome } from "./welcome.tsx";

Effect.runSync(Effect.sync(() => <Welcome name="Ada" />));
