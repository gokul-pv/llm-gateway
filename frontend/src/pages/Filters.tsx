import { type GatewayKey, useLoad } from "../api";

export interface Choice {
  model: string; // empty: all
  app: string;
}

/** Which model and which app. The same two lists on each page that shows single calls. */
export function Filters({ value, change }: { value: Choice; change: (to: Partial<Choice>) => void }) {
  const models = useLoad<string[]>("/logs/models");
  const apps = useLoad<GatewayKey[]>("/gateway-keys");
  return (
    <>
      <label>
        Model
        <select value={value.model} onChange={(event) => change({ model: event.target.value })}>
          <option value="">All models</option>
          {models.data?.map((each) => <option key={each}>{each}</option>)}
        </select>
      </label>
      <label>
        App
        <select value={value.app} onChange={(event) => change({ app: event.target.value })}>
          <option value="">All apps</option>
          {apps.data?.map((each) => (
            <option key={each.id} value={each.id}>
              {each.name}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}
