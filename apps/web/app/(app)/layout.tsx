import { Providers } from "@/components/providers";
import { Shell } from "@/components/shell";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <Providers>
      <Shell>{children}</Shell>
    </Providers>
  );
}
