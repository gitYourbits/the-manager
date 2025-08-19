import { useState } from "react";
import { useAuth } from "@/lib/auth";
import { useToast } from "@/hooks/use-toast";
import { ChatSidebar } from "../chat/ChatSidebar";
import { ChatInterface } from "../chat/ChatInterface";
import { SettingsPanel } from "../settings/SettingsPanel";

export interface Message {
  id: string;
  content: string;
  type: 'user' | 'assistant';
  timestamp: Date;
  files?: File[];
}

export interface Chat {
  id: string;
  title: string;
  messages: Message[];
  lastActivity: Date;
}

export const AppLayout = () => {
  const { api, user } = useAuth();
  const { toast } = useToast();
  const [chats, setChats] = useState<Chat[]>([]);
  const [activeChat, setActiveChat] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);

  const createNewChat = () => {
    const newChat: Chat = {
      id: Date.now().toString(),
      title: 'New Chat',
      messages: [],
      lastActivity: new Date(),
    };
    setChats(prev => [newChat, ...prev]);
    setActiveChat(newChat.id);
  };

  const deleteChat = (chatId: string) => {
    setChats(prev => prev.filter(chat => chat.id !== chatId));
    if (activeChat === chatId) {
      setActiveChat(null);
    }
  };

  const addMessage = async (content: string, files?: File[], mode?: 'personal' | 'global' | 'blended') => {
    if (!activeChat) return;

    const userMessage: Message = {
      id: Date.now().toString(),
      content,
      type: 'user',
      timestamp: new Date(),
      files,
    };

    setChats(prev => prev.map(chat => 
      chat.id === activeChat 
        ? { 
            ...chat, 
            messages: [...chat.messages, userMessage],
            lastActivity: new Date(),
            title: chat.messages.length === 0 ? content.slice(0, 30) + '...' : chat.title
          }
        : chat
    ));

    // If files attached, enqueue uploads to personal KB (non-blocking)
    if (files && files.length > 0) {
      try {
        await Promise.all(
          files.map((file) => api.uploadDoc({ file, scope: 'personal', metadata: {}, tags: [] }))
        );
        toast({ title: 'Uploads queued', description: `${files.length} file(s) will be indexed shortly.` });
      } catch (e: any) {
        toast({ title: 'File upload failed', description: e?.message || 'Unknown error', variant: 'destructive' });
      }
    }

    // Call backend /api/query/run
    try {
      const result = await api.runQuery(content, { mode: mode || 'blended' });
      const answer = result?.answer || "";
      const aiMessage: Message = {
        id: (Date.now() + 1).toString(),
        content: answer,
        type: 'assistant',
        timestamp: new Date(),
      };
      setChats(prev => prev.map(chat => 
        chat.id === activeChat 
          ? { ...chat, messages: [...chat.messages, aiMessage] }
          : chat
      ));
    } catch (e: any) {
      toast({ title: 'Query failed', description: e?.message || 'Unknown error', variant: 'destructive' });
    }
  };

  const currentChat = chats.find(chat => chat.id === activeChat);

  return (
    <div className="h-screen bg-background flex overflow-hidden">
      <ChatSidebar
        chats={chats}
        activeChat={activeChat}
        onSelectChat={setActiveChat}
        onNewChat={createNewChat}
        onDeleteChat={deleteChat}
        onOpenSettings={() => setShowSettings(true)}
      />
      
      <div className="flex-1 flex flex-col">
        <ChatInterface
          chat={currentChat}
          onSendMessage={addMessage}
          onNewChat={createNewChat}
        />
      </div>

      {showSettings && (
        <SettingsPanel onClose={() => setShowSettings(false)} />
      )}
    </div>
  );
};