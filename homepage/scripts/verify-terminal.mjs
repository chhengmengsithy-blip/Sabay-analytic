import puppeteer from "puppeteer-core";
const browser = await puppeteer.launch({ executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe", headless: "new", args: ["--no-sandbox"], defaultViewport: { width: 1600, height: 1000 } });
const page = await browser.newPage();
const errors = []; page.on("pageerror", (e) => errors.push(String(e).slice(0, 160)));
await page.goto("http://localhost:3100/terminal", { waitUntil: "networkidle2", timeout: 90000 });
await new Promise((r) => setTimeout(r, 9000));
const facts = await page.evaluate(() => {
  const text = document.body.innerText;
  const logos = document.querySelectorAll("aside svg").length;
  const rail = [...document.querySelectorAll("nav")].length;
  const chatComposer = document.querySelectorAll("textarea").length;
  const footnote = [...document.querySelectorAll("p")].find((p) => p.innerText.includes("Live feed. A dash"));
  const foot = footnote ? footnote.getBoundingClientRect() : null;
  return {
    hasDeskShellTicker: /⌘|SEARCH DESK|Best setup\s+Signals/.test(text),
    railCount: rail,
    logosInWatchlist: logos,
    chatTextareas: chatComposer,
    watchlistFootBottom: foot ? Math.round(foot.bottom) : null,
    viewport: window.innerHeight,
    scrollsBody: document.body.scrollHeight > window.innerHeight + 4,
  };
});
console.log(JSON.stringify(facts, null, 1));
await page.screenshot({ path: "shots/term-final-v7.png" });
console.log("errors:", errors.slice(0, 3));
await browser.close();
