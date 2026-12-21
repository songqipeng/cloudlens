"use client"
import { usePathname, useRouter } from "next/navigation"
import { useEffect, type ReactNode } from "react"
import { useAuth } from "@/contexts/auth-context"
import { AIChatbot } from "@/components/ai-chatbot"

export function WorkspaceGate({children}:{children:ReactNode}) {
  const path=usePathname()
  const router=useRouter()
  const {user,loading}=useAuth()
  const member=user && user.role!=="admin"
  useEffect(()=>{
    if(loading || path==="/login") return
    if(!user) router.replace("/login?redirect="+encodeURIComponent(path))
    else if(member && path!=="/enterprise") router.replace("/enterprise")
  },[user,loading,path,member,router])
  if(path==="/login") return children
  if(loading || !user || (member && path!=="/enterprise"))return <div role="status" className="grid min-h-screen place-items-center text-sm text-muted-foreground">正在加载工作台…</div>
  return <>{children}{!member && path!=="/enterprise" && <AIChatbot key={path.split("/")[2]||user.username}/>}</>
}
