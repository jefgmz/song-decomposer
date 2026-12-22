// Small inline icon set (stroke icons on a 20px grid), so there is no icon dependency.
import type { SVGProps } from "react";

export type IconName =
  | "play"
  | "pause"
  | "upload"
  | "download"
  | "trash"
  | "retry"
  | "back"
  | "file"
  | "midi"
  | "wave"
  | "alert"
  | "close"
  | "info"
  | "compare"
  | "swap"
  | "plus"
  | "minus"
  | "more"
  | "search"
  | "check"
  | "forward"
  | "lock"
  | "ear";

const PATHS: Record<IconName, string> = {
  play: "M6 4.5v11l9-5.5z",
  pause: "M6 4.5h3v11H6zM11 4.5h3v11h-3z",
  upload: "M10 13V3.5M6 7.5l4-4 4 4M3.5 13v3.5h13V13",
  download: "M10 3.5V13M6 9l4 4 4-4M3.5 13v3.5h13V13",
  trash: "M4 6h12M8 6V4h4v2M5.5 6l.8 10.5h7.4L14.5 6",
  retry: "M15.5 10a5.5 5.5 0 1 1-1.6-3.9M15.5 3.5v3.5H12",
  back: "M12 4.5L6.5 10l5.5 5.5",
  file: "M5 2.5h6.5L15 6v11.5H5zM11.5 2.5V6H15",
  midi: "M3 5.5h14v9H3zM6.5 5.5v5M10 5.5v5M13.5 5.5v5",
  wave: "M2.5 10h2l1.5-4 2 8 2-11 2 13 2-9 1.5 3h2",
  alert: "M10 3l8 14H2zM10 8.5v3.5M10 14.5v.5",
  close: "M5 5l10 10M15 5L5 15",
  compare: "M4 16.5V8M8 16.5V3.5M12 16.5V10.5M16 16.5V6",
  plus: "M10 4v12M4 10h12",
  minus: "M4 10h12",
  more: "M4.5 10h.01M10 10h.01M15.5 10h.01",
  search: "M9 14.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11zM13 13l4 4",
  check: "M4 10.5l4 4 8-9",
  forward: "M8 4.5l5.5 5.5L8 15.5",
  lock: "M5 9h10v7.5H5zM7 9V6.5a3 3 0 0 1 6 0V9",
  ear: "M6 8a4 4 0 1 1 8 0c0 3-3 3.5-3 6a2 2 0 0 1-3.7 1M8.5 8a1.5 1.5 0 1 1 3 0c0 1-1 1.2-1.2 2",
  swap: "M3.5 7h12M12.5 4l3 3-3 3M16.5 13h-12M7.5 10l-3 3 3 3",
  info: "M10 17.5a7.5 7.5 0 1 0 0-15 7.5 7.5 0 0 0 0 15zM10 9v5M10 6v.5",
};

interface Props extends SVGProps<SVGSVGElement> {
  name: IconName;
  size?: number;
}

export function Icon({ name, size = 18, ...rest }: Props) {
  const filled = name === "play" || name === "pause";
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      aria-hidden="true"
      focusable="false"
      fill={filled ? "currentColor" : "none"}
      stroke={filled ? "none" : "currentColor"}
      strokeWidth={name === "more" ? 2.6 : 1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      {...rest}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
