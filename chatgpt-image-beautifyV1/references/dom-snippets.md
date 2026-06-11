# DOM 片段（粘进 `browser_evaluate` 用）

这些 JS 必须以字符串传给 `browser_evaluate`（无法当文件执行），故集中放在这里，正文步骤 2/3 按编号引用。

- ① 出图判定谓词 —— 步骤 2 轮询用
- ② 取最新生成图 URL —— 步骤 3 第 1 步
- ③ fetch → base64 —— 步骤 3 第 2 步

---

## ① 出图判定谓词（步骤 2）
出现 `p=fsns` 的 estuary 生成图、且无"正在生成"文案即为完成。

```js
() => {
  const gen=[...document.querySelectorAll('img')].some(i=>i.src&&i.src.includes('estuary')&&i.src.includes('p=fsns'));
  const busy=/正在生成|生成更细致|Crafting/.test(document.body.innerText);
  return JSON.stringify({done: gen && !busy, gen, busy});
}
```
> 若页面 UI 语言不同导致一直 `busy:true`，放宽上面的 `busy` 正则，或直接看返回的 `gen` 是否为 true。

## ② 取最新生成图 URL（步骤 3）
只要 `p=fsns` 生成图，排除 `p=fs` 原图回传；按 id 去重后取最新一张。

```js
() => {
  const u=[...document.querySelectorAll('img')]
    .filter(i=>i.src&&i.src.includes('estuary')&&i.src.includes('p=fsns'))   // 只要生成图，排除 p=fs 原图回传
    .map(i=>i.src);
  const seen=new Set(),r=[]; for(const s of u){const id=(s.match(/id=([^&]+)/)||[])[1]; if(id&&!seen.has(id)){seen.add(id);r.push(s);}}
  return r[r.length-1] || '';
}
```

## ③ fetch → base64（步骤 3）
同源带 cookie 抓图转 base64；`browser_evaluate` 带 `filename:"gen.b64"`，落在 `.playwright-mcp\gen.b64`。把 `<上面拿到的URL>` 换成 ② 的结果。

```js
async () => { const r=await fetch("<上面拿到的URL>"); const b=new Uint8Array(await r.arrayBuffer());
  let s=''; for(let i=0;i<b.length;i++)s+=String.fromCharCode(b[i]); return btoa(s); }
```
