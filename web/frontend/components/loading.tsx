"use client"

import { useEffect, useState } from "react"

export function LoadingSpinner({ size = "md" }: { size?: "sm" | "md" | "lg" }) {
    const sizeClasses = {
        sm: "h-4 w-4",
        md: "h-8 w-8",
        lg: "h-12 w-12",
    }

    return (
        <div className={`${sizeClasses[size]} border-4 border-primary/20 border-t-primary rounded-full animate-spin`} />
    )
}

export function LoadingSkeleton({ className = "" }: { className?: string }) {
    return (
        <div className={`animate-pulse bg-muted rounded ${className}`} />
    )
}

export function RabbitLoading({ showText = true, delay = 0 }: { showText?: boolean, delay?: number }) {
    const [visible, setVisible] = useState(delay === 0)

    useEffect(() => {
        if (delay > 0) {
            const timer = setTimeout(() => setVisible(true), delay)
            return () => clearTimeout(timer)
        }
    }, [delay])

    return <div role="status" className="flex flex-col gap-3 items-center text-sm text-muted-foreground">
      <LoadingSpinner size="sm"/>
      {showText&&visible&&<span>正在加载数据…</span>}
    </div>
}

export function LoadingPage() {
    return (
        <div className="flex items-center justify-center min-h-[60vh]">
            <RabbitLoading delay={3000} />
        </div>
    )
}
