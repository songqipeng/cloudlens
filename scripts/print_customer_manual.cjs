// Print the offline edition in the desktop Chrome used for the product walkthrough.
const { chromium } = require("../web/frontend/node_modules/playwright");
const { pathToFileURL } = require("node:url");
const { resolve } = require("node:path");
const assert = require("node:assert/strict");
const file = resolve(__dirname, "../output/pdf/CloudLens-Product-Manual");

(async () => {
  const browser = await chromium.launch({channel:"chrome", headless:true});
  try {
    const p = await browser.newPage({viewport:{width:1366,height:900}, offline:true});
    p.setDefaultTimeout(3500);
    await p.goto(pathToFileURL(file+".html").href);
    await p.evaluate(()=>document.fonts.ready);
    await p.locator(".actions a").click();
    await p.locator(".roles a").first().click();
    assert.ok(p.url().endsWith("#topic03"));
    const input = p.getByRole("searchbox");
    await input.fill("拆分差额");
    await input.press("Enter");
    assert.ok(p.url().endsWith("#topic11"));
    await p.locator(".pic-normalize img").click();
    await p.locator("dialog[open]").waitFor();
    await p.keyboard.press("Escape");
    await input.fill("");
    await p.emulateMedia({media:"print"});
    const result = await p.evaluate(()=>{
      const issues=[],gaps={};
      for(const link of document.links)
        if(!document.querySelector(link.hash))issues.push(link.hash);
      for(const image of document.querySelectorAll("main img"))
        if(!image.naturalWidth || !image.src.startsWith("data:"))issues.push(image.alt);
      for(const page of document.querySelectorAll("section")){
        const bottom = page.querySelector("footer")?.getBoundingClientRect().top ?? page.getBoundingClientRect().bottom;
        const content = page.querySelector("article") ?? page.querySelector(".note");
        gaps[page.id]=Math.floor(bottom-content.getBoundingClientRect().bottom);
        if(gaps[page.id]<8 || page.scrollWidth>page.clientWidth)issues.push(page.id);
        for(const el of page.querySelectorAll("article>*"))
          if(el.scrollWidth>el.clientWidth+1)issues.push(page.id+"/"+el.tagName);
      }
      return {gaps,issues,figures:document.querySelectorAll("figure").length};
    });
    console.log(result);
    assert.deepEqual(result.issues,[]);
    await p.pdf({path:file+".pdf",printBackground:true,preferCSSPageSize:true,outline:true,tagged:true});
  } finally {
    await browser.close();
  }
})();
