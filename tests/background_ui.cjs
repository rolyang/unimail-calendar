const {chromium}=require(process.env.UNIMAIL_TEST_PLAYWRIGHT);
const fs=require('fs');
const path=require('path');
(async()=>{
    const dir=process.argv[2];
    const url=JSON.parse(fs.readFileSync(path.join(dir,'session.json'))).url;
    const browser=await chromium.launch({executablePath:process.env.UNIMAIL_TEST_EDGE,headless:true,
        args:['--disable-gpu','--disable-background-networking','--no-first-run']});
    try{
        const page=await browser.newPage();
        await page.goto(url);
        await page.locator('h1').waitFor();
        require('node:assert/strict').equal(await page.title(), 'UniMail Calendar');
        const cdp=await browser.newBrowserCDPSession();
        const {processInfo}=await cdp.send('SystemInfo.getProcessInfo');
        fs.writeFileSync(path.join(dir,'browser-pids.json'),JSON.stringify(processInfo.map(p=>p.id)));
        for(let i=0;i<200&&!fs.existsSync(path.join(dir,'close-ui'));i++)
            await new Promise(resolve=>setTimeout(resolve,200));
        await page.close();
    }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
