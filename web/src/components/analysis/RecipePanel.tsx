import { useState } from "react";
import { ApiError, api, isMissingEndpoint } from "../../api";
import type { RecipeStep } from "../../api/types";
import { useAsync } from "../../hooks/useAsync";
import { groupBy } from "../../lib/compare";
import { tier } from "../../lib/confidence";
import { readStored, writeStored } from "../../lib/storage";
import { ConfDots } from "../common/Confidence";
import { ErrorState } from "../common/ErrorState";
import { ProgressBar } from "../common/ProgressBar";
import { Panel, inlineMarkdown } from "./shared";
import { t, tn, useT } from "../../i18n";

const isKeys = (v: unknown): v is string[] => Array.isArray(v) && v.every((x) => typeof x === "string");

export function RecipePanel({ jobId }: { jobId: string }) {
  // The server writes the recipe in the language asked for.
  const { lang } = useT();
  const recipe = useAsync(() => api.getRecipe(jobId), `${jobId}|${lang}`);

  if (recipe.error) {
    if (!(recipe.error instanceof ApiError) || (recipe.error.status !== 404 && !isMissingEndpoint(recipe.error)))
      return <ErrorState error={recipe.error} onRetry={recipe.reload} />;
    return (
      <Panel title={t("recipe.title")}>
        <p>{t("recipe.none")}</p>
        <p className="muted">{isMissingEndpoint(recipe.error) ? t("recipe.update") : t("recipe.reanalyze")}</p>
      </Panel>
    );
  }
  if (!recipe.data)
    return (
      <p className="muted" role="status">
        {t("recipe.loading")}
      </p>
    );
  if (!recipe.data.steps.length)
    return (
      <Panel title={t("recipe.title")}>
        <p className="muted">{t("recipe.empty")}</p>
      </Panel>
    );
  return <Checklist jobId={jobId} steps={recipe.data.steps} />;
}

/**
 * Steps are remembered by position and confidence, which are the same in every language (group and title are
 * translated): switching language keeps the ticks, and a new analysis that changes a step shows it unticked again.
 */
const stepKeys = (steps: RecipeStep[]) => new Map(steps.map((s, i) => [s, `${i}|${s.confidence}`]));

function Checklist({ jobId, steps }: { jobId: string; steps: RecipeStep[] }) {
  const storageKey = `sd.recipe.${jobId}`;
  const [checked, setChecked] = useState<ReadonlySet<string>>(() => new Set(readStored(storageKey, isKeys, [])));
  const save = (next: Set<string>) => {
    setChecked(next);
    writeStored(storageKey, [...next]);
  };
  const toggle = (key: string) => {
    const next = new Set(checked);
    if (!next.delete(key)) next.add(key);
    save(next);
  };
  const keys = stepKeys(steps);
  const done = steps.filter((s) => checked.has(keys.get(s)!)).length;

  return (
    <Panel title={t("recipe.title")} lead={t("recipe.lead")}>
      <div className="recipe__progress">
        <span>
          {tn("recipe.progress", { done: <strong className="readout">{done}</strong>, total: <span className="readout">{steps.length}</span> })}
        </span>
        <ProgressBar value={done / steps.length} label={t("recipe.done")} />
        <button type="button" className="btn btn--ghost btn--sm" onClick={() => save(new Set())} disabled={done === 0}>
          {t("recipe.clear")}
        </button>
      </div>
      <div className="recipe">
        {[...groupBy(steps)].map(([group, list]) => (
          <fieldset key={group} className="recipe__group">
            <legend>{group}</legend>
            {list.map((s, i) => {
              const key = keys.get(s)!;
              const on = checked.has(key);
              const low = tier(s.confidence) === "low";
              return (
                <label key={`${key}-${i}`} className={["recipe__step", on && "recipe__step--done", low && "is-low"].filter(Boolean).join(" ")}>
                  <input type="checkbox" checked={on} onChange={() => toggle(key)} />
                  <span className="recipe__text">
                    <span className="recipe__title">
                      {low && t("recipe.possible")}
                      {s.title} <ConfDots c={s.confidence} />
                    </span>
                    <span className="recipe__detail">{inlineMarkdown(s.detail)}</span>
                  </span>
                </label>
              );
            })}
          </fieldset>
        ))}
      </div>
    </Panel>
  );
}
