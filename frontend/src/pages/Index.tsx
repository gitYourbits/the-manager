import { AppLayout } from "@/components/layout/AppLayout";
import { AuthProvider } from "@/lib/auth";

const Index = () => {
  return (
    <AuthProvider>
      <AppLayout />
    </AuthProvider>
  );
};

export default Index;
