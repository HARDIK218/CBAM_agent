import * as React from "react";
import { cn } from "@/lib/utils";

type Tone = "neutral" | "green" | "amber" | "red" | "blue";

const dotColor: Record<Tone, string> = {
  neutral: "bg-[#A1A1AA]",
  green: "bg-[#10B981]",
  amber: "bg-[#F59E0B]",
  red: "bg-[#EF4444]",
  blue: "bg-[#3B82F6]",
};

const chipStyle: Record<Tone, string> = {
  neutral: "bg-[#F4F4F5] text-[#52525B]",
  green: "bg-[#ECFDF5] text-[#047857]",
  amber: "bg-[#FFFBEB] text-[#B45309]",
  red: "bg-[#FEF2F2] text-[#B91C1C]",
  blue: "bg-[#EFF6FF] text-[#1D4ED8]",
};

export function StatusDot({
  tone = "neutral",
  children,
  className,
}: {
  tone?: Tone;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11.5px] font-medium whitespace-nowrap",
        chipStyle[tone],
        className
      )}
    >
      <span className={cn("h-1.5 w-1.5 rounded-full shrink-0", dotColor[tone])} />
      {children}
    </span>
  );
}
