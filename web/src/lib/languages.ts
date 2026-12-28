/** The languages of the page where a file is kept, and where in the world they are read. */

import en from "../lang/en.json";

export type Words = typeof en;
export const ENGLISH: Words = en;

const files = import.meta.glob<Words>(["../lang/*.json", "!../lang/en.json"], { import: "default" });

/** Each language by its own name, because that is the one its readers look for. */
export const LANGUAGES: Record<string, string> = {
  en: "English",
  hi: "हिन्दी",
  bn: "বাংলা",
  te: "తెలుగు",
  mr: "मराठी",
  ta: "தமிழ்",
  ur: "اردو",
  gu: "ગુજરાતી",
  kn: "ಕನ್ನಡ",
  ml: "മലയാളം",
  or: "ଓଡ଼ିଆ",
  pa: "ਪੰਜਾਬੀ",
  as: "অসমীয়া",
  ne: "नेपाली",
  ar: "العربية",
  de: "Deutsch",
  es: "Español",
  fa: "فارسی",
  fil: "Filipino",
  fr: "Français",
  id: "Bahasa Indonesia",
  it: "Italiano",
  ja: "日本語",
  ko: "한국어",
  nl: "Nederlands",
  pl: "Polski",
  pt: "Português",
  ru: "Русский",
  sw: "Kiswahili",
  th: "ไทย",
  tr: "Türkçe",
  uk: "Українська",
  vi: "Tiếng Việt",
  zh: "简体中文",
};

export const RIGHT_TO_LEFT = new Set(["ar", "fa", "ur"]);

export const read = async (code: string): Promise<Words> => (code === "en" ? ENGLISH : files[`../lang/${code}.json`]!());

/** The first of these languages that the page has. Browsers write them as "pt-BR". */
export function pick(wanted: readonly (string | null | undefined)[]): string {
  for (const one of wanted) {
    const code = one?.toLowerCase().split("-")[0] ?? "";
    if (Object.hasOwn(LANGUAGES, code)) return code;
    if (code === "tl") return "fil";
  }
  return "en";
}

/** Puts the values into a sentence. A Latin file name inside Arabic text keeps its own direction. */
export function fill(text: string, values: Record<string, string>, code = "en"): string {
  const [from, to] = RIGHT_TO_LEFT.has(code) ? ["\u2068", "\u2069"] : ["", ""];
  return text.replace(/\{(\w+)\}/g, (hole, name: string) => (name in values ? `${from}${values[name]}${to}` : hole));
}

export function size(value: number, code: string): string {
  const step = value < 1024 ? 0 : value < 1024 ** 2 ? 1 : 2;
  return new Intl.NumberFormat(code, {
    style: "unit",
    unit: (["byte", "kilobyte", "megabyte"] as const)[step],
    unitDisplay: step === 0 ? "long" : "short",
    maximumFractionDigits: step === 0 || value >= 100 * 1024 ** step ? 0 : 1,
    // The pieces are numbered 1 to 5 everywhere, so other numbers are written the same way.
    numberingSystem: "latn",
  }).format(value / 1024 ** step);
}

/** Widely read languages of each country, also those the page does not have. The names come from the browser. */
const COUNTRIES = `
AD ca es fr|AE ar en|AF fa ps|AG en|AL sq|AM hy ru|AO pt|AR es|AT de|AU en|AZ az|BA bs hr sr|BB en|BD bn|BE nl fr de
BF fr|BG bg|BH ar en|BI rn fr en|BJ fr|BN ms en|BO es qu ay|BR pt|BS en|BT dz ne en|BW en tn|BY be ru|BZ en es
CA en fr|CD fr ln sw|CF fr sg|CG fr ln|CH de fr it|CI fr|CL es|CM fr en|CN zh|CO es|CR es|CU es|CV pt|CY el tr|CZ cs
DE de|DJ fr ar so|DK da|DM en|DO es|DZ ar fr|EC es qu|EE et ru|EG ar|ER ti ar|ES es ca gl eu|ET am om|FI fi sv
FJ en fj hi|FM en|FR fr|GA fr|GB en cy|GD en|GE ka|GH en ak|GM en|GN fr|GQ es fr pt|GR el|GT es|GW pt|GY en
HK zh en|HN es|HR hr|HT ht fr|HU hu|ID id jv|IE en ga|IL he ar|IN hi en bn te mr ta ur gu kn ml or pa as ne|IQ ar ku
IR fa az|IS is|IT it|JM en|JO ar|JP ja|KE sw en|KG ky ru|KH km|KI en|KM ar fr|KN en|KP ko|KR ko|KW ar|KZ kk ru|LA lo
LB ar fr|LC en|LI de|LK si ta en|LR en|LS st en|LT lt|LU lb fr de|LV lv ru|LY ar|MA ar fr|MC fr|MD ro ru|ME sr
MG mg fr|MH mh en|MK mk sq|ML bm fr|MM my|MN mn|MO zh pt|MR ar fr|MT mt en|MU en fr|MV dv|MW en ny|MX es|MY ms en zh ta
MZ pt|NA en af|NE ha fr|NG en ha yo ig|NI es|NL nl|NO no|NP ne|NR en|NZ en mi|OM ar en|PA es|PE es qu|PG en tpi
PH fil en|PK ur en pa|PL pl|PR es en|PS ar|PT pt|PW en|PY es gn|QA ar en|RO ro|RS sr|RU ru|RW rw en fr sw|SA ar|SB en
SC en fr|SD ar en|SE sv|SG en zh ms ta|SI sl|SK sk|SL en|SM it|SN fr wo|SO so ar|SR nl|SS en ar|ST pt|SV es|SY ar
SZ en ss|TD fr ar|TG fr|TH th|TJ tg ru|TL pt tet|TM tk ru|TN ar fr|TO to en|TR tr ku|TT en|TV en|TW zh|TZ sw en|UA uk ru
UG en sw lg|US en es|UY es|UZ uz ru|VA it|VC en|VE es|VN vi|VU bi en fr|WS sm en|XK sq sr|YE ar|ZA en zu xh af|ZM en
ZW en sn nd`;

/** India's states and union territories. Browsers have no names for them. */
const STATES = `
Andhra Pradesh:te ur|Arunachal Pradesh:en hi as|Assam:as bn brx|Bihar:hi ur mai bho|Chhattisgarh:hi hne|Goa:kok mr en
Gujarat:gu hi|Haryana:hi pa|Himachal Pradesh:hi|Jharkhand:hi sat bn|Karnataka:kn ur te|Kerala:ml ta
Madhya Pradesh:hi|Maharashtra:mr hi ur|Manipur:mni en|Meghalaya:en kha|Mizoram:lus en|Nagaland:en
Odisha:or hi|Punjab:pa hi|Rajasthan:hi raj|Sikkim:ne en|Tamil Nadu:ta te|Telangana:te ur|Tripura:bn
Uttar Pradesh:hi ur|Uttarakhand:hi|West Bengal:bn ne hi ur
Andaman and Nicobar Islands:hi bn ta te|Chandigarh:pa hi en|Dadra and Nagar Haveli and Daman and Diu:gu hi mr
Delhi:hi pa ur en|Jammu and Kashmir:ur hi ks doi|Ladakh:hi ur lbj|Lakshadweep:ml|Puducherry:ta te ml fr`;

/** Languages that browsers have no name for. */
const UNNAMED: Record<string, string> = { hne: "Chhattisgarhi", lbj: "Ladakhi" };

const entries = (table: string) => table.trim().split(/[|\n]/);

export interface Place {
  name: string;
  /** Everything someone may type to find it. */
  keys: string[];
  here: string[];
  /** English names of the languages that the page does not have. */
  missing: string[];
}

const plain = (text: string) =>
  text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").normalize("NFC").toLowerCase().trim();

function namesIn(code: string, type: "region" | "language") {
  const names = new Intl.DisplayNames([code], { type });
  return (what: string) => names.of(what) ?? what;
}

let places: Place[] | undefined;

export function allPlaces(): Place[] {
  if (places) return places;
  const country = namesIn("en", "region");
  const language = namesIn("en", "language");
  const own = new Map(Object.keys(LANGUAGES).map((code) => [code, namesIn(code, "region")]));
  const make = (name: string, codes: string[], others: string[] = []): Place => {
    const here = codes.filter((code) => code in LANGUAGES);
    const missing = codes.filter((code) => !(code in LANGUAGES)).map((code) => UNNAMED[code] ?? language(code));
    return { name, keys: [name, ...others, ...missing].map(plain), here, missing };
  };
  places = [
    ...entries(STATES).map((entry) => {
      const [name, codes] = entry.split(":") as [string, string];
      return make(`${name}, India`, codes.split(" "), [name]);
    }),
    ...entries(COUNTRIES).map((entry) => {
      const [region, ...codes] = entry.split(" ") as [string, ...string[]];
      // Also by the name that people there use: Deutschland, 日本.
      return make(country(region), codes, codes.flatMap((code) => own.get(code)?.(region) ?? []));
    }),
  ];
  return places;
}

/** Languages and places whose name, or a word of it, begins with what was typed. */
export function find(typed: string): { languages: string[]; places: Place[] } {
  const text = plain(typed);
  if (!text) return { languages: Object.keys(LANGUAGES), places: [] };
  const english = namesIn("en", "language");
  const fits = (key: string) => key.startsWith(text) || key.includes(` ${text}`);
  return {
    languages: Object.keys(LANGUAGES).filter((code) => [LANGUAGES[code]!, english(code)].map(plain).some(fits)),
    places: allPlaces()
      .filter(({ keys }) => keys.some(fits))
      .slice(0, 8),
  };
}
