import { common } from "./en/common";
import { dashboard } from "./en/dashboard";
import { runs } from "./en/runs";
import { workspace } from "./en/workspace";

const english = { ...common, ...dashboard, ...runs, ...workspace } as const;
export type MessageKey = keyof typeof english;

const catalogs = { en: english } satisfies Record<string, Record<MessageKey, string>>;
export const locale: keyof typeof catalogs = "en";

export function hasMessage(key: string): key is MessageKey {
  return Object.hasOwn(catalogs[locale], key);
}

type Slots<Text extends string> = Text extends `${string}{${infer Name}}${infer Rest}` ? Name | Slots<Rest> : never;
type Values = Record<string, string | number>;
type Arguments<K extends MessageKey> = [Slots<(typeof english)[K]>] extends [never]
  ? []
  : [values: Record<Slots<(typeof english)[K]>, string | number>];

export function t<K extends MessageKey>(key: K, ...args: Arguments<K>): string {
  const template = catalogs[locale][key];
  const values: Values | undefined = args[0];
  if (!values) return template;
  return template.replace(/\{(\w+)\}/g, (_, name: string) => String(values[name]));
}
