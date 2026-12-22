import { useMemo } from "react";
import { isMissingEndpoint } from "../../api";
import type { Notes, SongReport } from "../../api/types";
import type { MixerStore } from "../../audio/mixer";
import type { TrackPlayer } from "../../audio/useTrackPlayer";
import type { AsyncState } from "../../hooks/useAsync";
import type { RollKind } from "../../lib/notes";
import { cleanNotes } from "../../lib/notes";
import { barStarts } from "../../lib/timeline";
import { Panel } from "../analysis/shared";
import { ErrorState } from "../common/ErrorState";
import { PianoRoll } from "./PianoRoll";
import type { MsgKey } from "../../i18n";
import { t } from "../../i18n";

const TEXT: Record<RollKind, { title: MsgKey; lead: MsgKey; none: MsgKey }> = {
  bass: { title: "roll.bass.title", lead: "roll.bass.lead", none: "roll.bass.none" },
  drums: { title: "roll.drums.title", lead: "roll.drums.lead", none: "roll.drums.none" },
};

interface Props {
  kind: RollKind;
  state: AsyncState<Notes>;
  report: SongReport;
  track: TrackPlayer;
  mixer: MixerStore;
}

export function RollPanel({ kind, state, report, track, mixer }: Props) {
  const raw = state.data?.[kind];
  const notes = useMemo(() => cleanNotes(raw), [raw]);
  const starts = useMemo(() => barStarts(report, track.duration), [report, track.duration]);
  const text = TEXT[kind];
  return (
    <Panel title={t(text.title)} lead={notes.length ? t(text.lead) : undefined} className="span-12">
      {state.error ? (
        isMissingEndpoint(state.error) ? (
          <p className="muted">{t("roll.update")}</p>
        ) : (
          <ErrorState error={state.error} onRetry={state.reload} />
        )
      ) : !state.data ? (
        <div className="roll__loading" role="status" aria-label={t("roll.loading")} />
      ) : notes.length ? (
        <PianoRoll
          kind={kind}
          notes={notes}
          track={track}
          mixer={mixer}
          barStarts={starts}
          sections={report.arrangement?.sections}
          timeSignature={report.tempo?.time_signature}
        />
      ) : (
        <p className="muted">{t(text.none)}</p>
      )}
    </Panel>
  );
}
