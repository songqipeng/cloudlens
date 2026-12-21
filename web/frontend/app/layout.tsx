import type { Metadata } from "next";
import "./globals.css";
import "./desktop.css";
import { AccountProvider } from "@/contexts/account-context";
import { LocaleProvider } from "@/contexts/locale-context";
import { AuthProvider } from "@/contexts/auth-context";
import { ToastContainer } from "@/components/ui/toast";
import { WorkspaceGate } from "@/components/workspace-gate";

export const metadata: Metadata = {
  title: "CloudLens - 多云资源治理平台",
  description: "企业级多云资源治理与分析工具",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `try{const ui=new URLSearchParams(location.search).get("preview"),html=document.documentElement;html.dataset.theme=ui==="B"?"dark":ui==="A"||ui==="C"?"light":localStorage.getItem("cl-theme")==="dark"?"dark":"light";if(ui==="A")html.dataset.preview="A"}catch{}`,
          }}
        />
      </head>
      <body className="antialiased" suppressHydrationWarning>
        <LocaleProvider>
          <AuthProvider>
            <AccountProvider>
              <WorkspaceGate>{children}</WorkspaceGate>
              <ToastContainer />
            </AccountProvider>
          </AuthProvider>
        </LocaleProvider>
      </body>
    </html>
  );
}
