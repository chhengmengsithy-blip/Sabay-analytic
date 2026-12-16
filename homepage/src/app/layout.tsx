import type { Metadata, Viewport } from "next";
import { Instrument_Sans, JetBrains_Mono, Kantumruy_Pro, Sora } from "next/font/google";
import { ScrollReveal } from "@/components/motion/scroll-reveal";
import { THEME_SCRIPT } from "@/components/theme/theme-toggle";
import "@/styles/globals.css";

const sans = Instrument_Sans({
  subsets: ["latin"],
  variable: "--font-ui-face",
  display: "swap",
});

// Geometric display face for headlines. Sora carries the tight, heavy look the
// reference uses at large sizes; body copy stays on Instrument Sans.
const display = Sora({
  subsets: ["latin"],
  variable: "--font-display-face",
  display: "swap",
  weight: ["600", "700", "800"],
});

const mono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono-face",
  display: "swap",
});

// Khmer has different metrics and shaping from the Latin UI face. Loading it
// explicitly prevents the browser from substituting a system font that clips
// vowel marks in the bilingual news and AI desk cards.
const khmer = Kantumruy_Pro({
  subsets: ["khmer"],
  variable: "--font-khmer",
  display: "swap",
  weight: ["400", "500", "600"],
});

export const metadata: Metadata = {
  title: {
    default: "SABAY Analytics · Market analysis workspace",
    template: "%s · SABAY Analytics",
  },
  description:
    "A structured workspace for forex, bitcoin, gold and energy. Licensed market data, fixed analysis rules and signals you can audit.",
  applicationName: "SABAY Analytics",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: dark)", color: "#101013" },
    { media: "(prefers-color-scheme: light)", color: "#f4f3ee" },
  ],
  colorScheme: "dark light",
};

/**
 * Strip attributes that browser extensions inject before React hydrates.
 *
 * Shopping/price-protection extensions (Bitdefender, SafePrice and similar)
 * stamp `bis_skin_checked` on every element they scan. React diffs the DOM
 * against its own render, finds attributes it never emitted, and reports a
 * hydration mismatch on a tree that is actually correct. `suppressHydrationWarning`
 * cannot help here: it only covers the element that carries it, so silencing
 * 142 descendants would mean annotating the whole app.
 *
 * This runs synchronously in <head>, so the attributes are gone before React
 * touches the DOM. It only ever removes a known-foreign attribute, never app
 * markup, so real mismatches are still reported.
 */
const STRIP_EXTENSION_ATTRS = `(function(){try{
  /*
   * Browser extensions stamp attributes onto our HTML before React hydrates.
   * React then sees them as client-only and warns about every one.
   *
   * Listing the known names is not enough. Some extensions mint a random
   * per-install suffix (__processed_<uuid>__), so a fixed list goes stale the
   * moment the user reinstalls or a second extension activates. We therefore
   * match the shapes instead of the names:
   *
   *   bis_skin_checked / bis_register   -- Bitdefender, fixed names
   *   __processed_<uuid>__              -- Bitdefender wrapper, randomised
   *   __<something>_<uuid>__            -- same family, other prefixes
   *   data-new-gr-c-s-check-loaded      -- Grammarly
   *   data-gr-ext-installed             -- Grammarly
   *   cz-shortcut-listen                -- ColorZilla
   *
   * Anything matching is decoration injected by software we do not control,
   * so removing it before hydration is correct: it is not part of the app.
   */
  var EXACT=['bis_skin_checked','bis_register','data-new-gr-c-s-check-loaded',
             'data-gr-ext-installed','cz-shortcut-listen'];
  var uuidish=/^__.*_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}__$/i;
  var isExt=function(n){
    if(EXACT.indexOf(n)!==-1)return true;
    if(uuidish.test(n))return true;
    return n.indexOf('__processed_')===0;
  };
  var strip=function(node){
    if(!node||node.nodeType!==1||!node.attributes)return;
    for(var i=node.attributes.length-1;i>=0;i--){
      if(isExt(node.attributes[i].name)) node.removeAttribute(node.attributes[i].name);
    }
  };
  var stripTree=function(node){
    strip(node);
    if(node&&node.querySelectorAll){
      var sub=node.querySelectorAll('*');
      for(var s=0;s<sub.length;s++) strip(sub[s]);
    }
  };
  stripTree(document.documentElement);
  if(document.body) stripTree(document.body);
  new MutationObserver(function(muts){
    for(var m=0;m<muts.length;m++){
      var t=muts[m].target;
      if(muts[m].type==='attributes'){ strip(t); }
      else if(muts[m].addedNodes){
        for(var k=0;k<muts[m].addedNodes.length;k++) stripTree(muts[m].addedNodes[k]);
      }
    }
  }).observe(document.documentElement,{subtree:true,childList:true,attributes:true});
}catch(e){}})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`${sans.variable} ${mono.variable} ${display.variable} ${khmer.variable}`}
      suppressHydrationWarning
    >
      <head>
        {/* Resolve the theme before the first paint so light mode never flashes
            dark. Runs synchronously, before any stylesheet is applied. */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
        <script
          // Runs before the body parses, so extension attributes never reach
          // React's hydration diff. See STRIP_EXTENSION_ATTRS above.
          dangerouslySetInnerHTML={{ __html: STRIP_EXTENSION_ATTRS }}
        />
      </head>
      <body className="grain min-h-dvh antialiased">
        <div className="ambient-field" aria-hidden />
        <div className="ambient-grid" aria-hidden />
        <div className="relative z-10">{children}</div>
        <ScrollReveal />
      </body>
    </html>
  );
}
