import { useState, useRef } from "react";
import { useAuth } from "@/lib/auth";
import { useToast } from "@/hooks/use-toast";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Send, Paperclip, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

interface ChatInputProps {
  onSend: (content: string, files?: File[], mode?: 'personal' | 'global' | 'blended') => void;
}

export const ChatInput = ({ onSend }: ChatInputProps) => {
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [mode, setMode] = useState<'personal' | 'global' | 'blended'>("blended");
  const { user } = useAuth();
  const { toast } = useToast();

  const handleSend = () => {
    if (!message.trim()) return;
    if (!user) {
      toast({ title: 'Running as guest', description: 'Login for personalized memory and personal KB access.' });
    }
    onSend(message, files.length > 0 ? files : undefined, mode);
    setMessage("");
    setFiles([]);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const selectedFiles = Array.from(e.target.files || []);
    setFiles(prev => [...prev, ...selectedFiles]);
  };

  const removeFile = (index: number) => {
    setFiles(prev => prev.filter((_, i) => i !== index));
  };

  return (
    <div className="space-y-3">
      {/* File Attachments */}
      {files.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {files.map((file, index) => (
            <div
              key={index}
              className="flex items-center gap-2 bg-secondary rounded-lg px-3 py-2 text-sm"
            >
              <Paperclip className="w-4 h-4" />
              <span className="truncate max-w-xs">{file.name}</span>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => removeFile(index)}
                className="h-auto p-0 hover:bg-transparent"
              >
                <X className="w-3 h-3" />
              </Button>
            </div>
          ))}
        </div>
      )}

      {/* Input Area */}
      <div className="flex gap-3 items-end">
        <div className="flex-1 relative">
          <Textarea
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyPress={handleKeyPress}
            placeholder="Type your message..."
            className="min-h-[60px] max-h-[200px] resize-none bg-secondary border-0 focus-visible:ring-1 focus-visible:ring-ring pr-12"
            rows={1}
          />
          
          {/* File Upload Button */}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => fileInputRef.current?.click()}
            className="absolute right-2 top-2 h-8 w-8 p-0"
          >
            <Paperclip className="w-4 h-4" />
          </Button>
          
          <input
            ref={fileInputRef}
            type="file"
            multiple
            className="hidden"
            onChange={handleFileSelect}
          />
        </div>

        {/* Mode Selector */}
        <div className="w-36">
          <Select value={mode} onValueChange={(v) => setMode(v as any)}>
            <SelectTrigger className="bg-secondary border-0">
              <SelectValue placeholder="Mode" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="blended">Blended</SelectItem>
              <SelectItem value="personal">Personal</SelectItem>
              <SelectItem value="global">Global</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <Button
          onClick={handleSend}
          disabled={!message.trim()}
          className="bg-gradient-primary hover:opacity-80 transition-opacity h-[60px] px-6"
        >
          <Send className="w-4 h-4" />
        </Button>
      </div>
    </div>
  );
};