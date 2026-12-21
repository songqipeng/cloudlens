import { test, expect } from '@playwright/test';

test.beforeEach(async({page})=>{
  const login=await page.request.post((process.env.E2E_API_BASE||"http://localhost:8000")+"/api/auth/login",{data:{username:process.env.E2E_AUTH_USERNAME,password:process.env.E2E_AUTH_PASSWORD}})
  expect(login.ok()).toBeTruthy()
})

test('检查AI Chatbot是否显示', async ({ page }) => {
  // 访问首页
  await page.goto('/a/'+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||'cf'));
  
  // 等待页面加载
  await page.waitForLoadState('networkidle');
  
  // 等待一下确保React组件渲染完成
  await page.waitForTimeout(2000);
  
  // 检查AI Chatbot按钮是否存在
  const chatbotButton = page.locator('button[aria-label="打开AI助手"]');
  
  // 检查按钮是否可见
  await expect(chatbotButton).toBeVisible({ timeout: 5000 });
  
  // 检查按钮位置（应该在右下角）
  const box = await chatbotButton.boundingBox();
  if (box) {
    console.log(`按钮位置: x=${box.x}, y=${box.y}, width=${box.width}, height=${box.height}`);
    console.log(`窗口大小: ${await page.viewportSize()?.width}x${await page.viewportSize()?.height}`);
  }
  
  // 截图保存
  await page.screenshot({ path: 'test-results/chatbot-button-check.png', fullPage: true });
  
  console.log('✅ AI Chatbot按钮已找到并可见');
});

test('测试AI Chatbot交互', async ({ page }) => {
  // 访问首页
  await page.goto('/a/'+encodeURIComponent(process.env.E2E_AUTH_ACCOUNT||'cf'));
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(2000);
  
  // 点击AI Chatbot按钮
  const chatbotButton = page.locator('button[aria-label="打开AI助手"]');
  await chatbotButton.click();
  
  // 等待聊天窗口打开
  await page.waitForTimeout(1000);
  
  // 检查聊天窗口是否显示
  const chatWindow = page.getByRole('heading',{name:'CloudLens AI',exact:true});
  await expect(chatWindow).toBeVisible({ timeout: 3000 });
  
  // 截图
  await page.screenshot({ path: 'test-results/chatbot-window-open.png', fullPage: true });
  
  const box=page.getByRole('textbox',{name:/输入您的问题/})
  await box.fill('本月资源成本')
  await expect(page.getByRole('button',{name:'发送',exact:true})).toBeEnabled()
  await page.getByRole('button',{name:'最小化'}).click()
  await expect(chatbotButton).toBeVisible()
  await expect(chatWindow).toHaveCount(0)
});
