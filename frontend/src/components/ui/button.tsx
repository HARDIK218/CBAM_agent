import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#111827]/15 disabled:pointer-events-none disabled:opacity-40 cursor-pointer",
  {
    variants: {
      variant: {
        default: "bg-[#111827] text-white hover:bg-[#1F2937] shadow-[0_1px_2px_rgba(0,0,0,0.08)]",
        outline: "border border-[#E4E4E7] bg-white text-[#18181B] hover:bg-[#FAFAFA] shadow-[0_1px_1px_rgba(0,0,0,0.02)]",
        ghost: "text-[#52525B] hover:bg-[#F4F4F5] hover:text-[#111827]",
        emerald: "bg-[#059669] text-white hover:bg-[#047857] shadow-[0_1px_2px_rgba(5,150,105,0.18)]",
        danger: "border border-[#FECACA] bg-white text-[#DC2626] hover:bg-[#FEF2F2]",
      },
      size: {
        default: "h-9 px-3.5",
        sm: "h-8 px-3 text-[12.5px]",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, ...props }, ref) => (
    <button
      ref={ref}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
);
Button.displayName = "Button";
