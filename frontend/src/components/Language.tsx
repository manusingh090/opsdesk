export const LANGUAGE_NAMES: Record<string, string> = {
  en: "English",
  ar: "Arabic",
  hi: "Hindi",
  es: "Spanish",
  fr: "French",
  de: "German",
  pt: "Portuguese",
  it: "Italian",
  ru: "Russian",
  zh: "Chinese",
  ja: "Japanese",
  th: "Thai",
  ml: "Malayalam",
  ta: "Tamil",
  mr: "Marathi",
  ur: "Urdu",
};

export const languageName = (code: string | null | undefined) => LANGUAGE_NAMES[code ?? "en"] ?? code ?? "English";
export const isForeign = (code: string | null | undefined) => !!code && code !== "en";

/** English shown under an original in another language (the original is never replaced). */
export function Translated({ text, from, label }: { text: string; from: string | null | undefined; label?: string }) {
  return (
    <div className="translated">
      <span className="translated-label">{label ?? `Translated from ${languageName(from)}`}</span>
      <p className="pre">{text}</p>
    </div>
  );
}
