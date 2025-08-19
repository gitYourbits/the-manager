import { useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { useToast } from "@/hooks/use-toast";

export const AuthDialog = ({
  trigger,
  onAuthenticated,
}: {
  trigger: React.ReactNode;
  onAuthenticated?: () => void;
}) => {
  const { login, register } = useAuth();
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"login" | "register">("login");
  const [loading, setLoading] = useState(false);

  const submit = async () => {
    try {
      setLoading(true);
      if (mode === "login") {
        await login(email, password);
        toast({ title: "Logged in" });
      } else {
        if (!username.trim()) throw new Error("Username required");
        await register(email, username, password);
        toast({ title: "Registered and logged in" });
      }
      setOpen(false);
      onAuthenticated?.();
    } catch (e: any) {
      toast({ title: "Auth failed", description: e?.message || "Unknown error", variant: "destructive" });
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{mode === "login" ? "Login" : "Register"}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3">
          <Input placeholder="Email" type="email" value={email} onChange={e => setEmail(e.target.value)} />
          {mode === "register" && (
            <Input placeholder="Username" value={username} onChange={e => setUsername(e.target.value)} />
          )}
          <Input placeholder="Password" type="password" value={password} onChange={e => setPassword(e.target.value)} />
          <div className="flex gap-2 justify-between">
            <Button variant="outline" onClick={() => setMode(m => (m === "login" ? "register" : "login"))}>
              {mode === "login" ? "Switch to Register" : "Switch to Login"}
            </Button>
            <Button onClick={submit} disabled={loading || !email || !password}>
              {loading ? "Please wait" : mode === "login" ? "Login" : "Register"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};


