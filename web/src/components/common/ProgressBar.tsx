export function ProgressBar({ value, label }: { value: number; label: string }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(v * 100)} aria-label={label} aria-valuetext={`${Math.round(v * 100)} %`}>
      <div className="progress__fill" style={{ transform: `scaleX(${v})` }} />
    </div>
  );
}
