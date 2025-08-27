import { X, Bot, MessageSquare, Upload, Zap, FileText, Globe, User, Palette, Shield, Database, Trash2, ListChecks } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { useToast } from "@/hooks/use-toast";

interface SettingsPanelProps {
  onClose: () => void;
}

export const SettingsPanel = ({ onClose }: SettingsPanelProps) => {
  const { api, user } = useAuth();
  const { toast } = useToast();
  const [uploadingGlobal, setUploadingGlobal] = useState(false);
  const [uploadingPersonal, setUploadingPersonal] = useState(false);
  const [globalFiles, setGlobalFiles] = useState<Array<{id: string; title: string; status: string; created_at: string}>>([]);
  const [personalFiles, setPersonalFiles] = useState<Array<{id: string; title: string; status: string; created_at: string}>>([]);
  const [diagScope, setDiagScope] = useState<"personal" | "global">("personal");
  const [diagLoading, setDiagLoading] = useState(false);
  const [diagData, setDiagData] = useState<{ vector_store_id?: string; files: Array<{ id: string; status?: string }> }>({ files: [] });

  const refreshDocs = async () => {
    try {
      const [g, p] = await Promise.all([
        api.listDocs({ scope: 'global' }).catch(() => ({ results: [] } as any)),
        api.listDocs({ scope: 'personal' }).catch(() => ({ results: [] } as any)),
      ]);
      setGlobalFiles(g.results || []);
      setPersonalFiles(p.results || []);
    } catch {}
  };

  const refreshDiagnostics = async (scope: "personal" | "global") => {
    try {
      setDiagLoading(true);
      const res = await api.listVectorStoreFiles({ scope });
      setDiagData(res);
    } catch (e: any) {
      setDiagData({ files: [] });
      toast({ title: 'Diagnostics failed', description: e?.message || 'Unknown error', variant: 'destructive' });
    } finally {
      setDiagLoading(false);
    }
  };

  useEffect(() => {
    void refreshDocs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="bg-background border border-border rounded-xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-border flex-shrink-0">
          <h2 className="text-xl font-semibold">Settings</h2>
          <Button variant="ghost" size="sm" onClick={onClose}>
            <X className="w-4 h-4" />
          </Button>
        </div>

        {/* Content */}
        <div className="flex-1 overflow-y-auto">
          <div className="h-full p-6">
            <Tabs defaultValue="assistant" className="space-y-6">
            <TabsList className="grid w-full grid-cols-5">
              <TabsTrigger value="assistant">
                <Bot className="w-4 h-4 mr-1" />
                <span className="hidden sm:inline">Assistant</span>
              </TabsTrigger>
              <TabsTrigger value="knowledge">
                <FileText className="w-4 h-4 mr-1" />
                <span className="hidden sm:inline">Knowledge</span>
              </TabsTrigger>
              <TabsTrigger value="chat">
                <MessageSquare className="w-4 h-4 mr-1" />
                <span className="hidden sm:inline">Chat</span>
              </TabsTrigger>
              <TabsTrigger value="appearance">
                <Palette className="w-4 h-4 mr-1" />
                <span className="hidden sm:inline">Theme</span>
              </TabsTrigger>
              <TabsTrigger value="advanced">
                <Zap className="w-4 h-4 mr-1" />
                <span className="hidden sm:inline">Advanced</span>
              </TabsTrigger>
            </TabsList>

            <TabsContent value="assistant" className="space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle>Assistant Configuration</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="space-y-2">
                    <Label htmlFor="assistant-name">Assistant Name</Label>
                    <Input
                      id="assistant-name"
                      placeholder="My AI Assistant"
                      className="bg-secondary border-0"
                    />
                  </div>
                  
                  <div className="space-y-2">
                    <Label htmlFor="system-prompt">System Prompt</Label>
                    <Textarea
                      id="system-prompt"
                      placeholder="You are a helpful AI assistant..."
                      className="min-h-[120px] bg-secondary border-0 resize-none"
                    />
                  </div>

                   <div className="space-y-2">
                     <Label htmlFor="model-select">AI Model</Label>
                     <Select defaultValue="gpt-4">
                       <SelectTrigger className="bg-secondary border-0">
                         <SelectValue />
                       </SelectTrigger>
                       <SelectContent>
                         <SelectItem value="gpt-4">GPT-4</SelectItem>
                         <SelectItem value="gpt-3.5-turbo">GPT-3.5 Turbo</SelectItem>
                         <SelectItem value="claude-3">Claude 3</SelectItem>
                         <SelectItem value="custom">Custom Model</SelectItem>
                       </SelectContent>
                     </Select>
                   </div>

                   <div className="space-y-2">
                     <Label htmlFor="temperature">Response Creativity</Label>
                     <Input
                       id="temperature"
                       type="range"
                       min="0"
                       max="2"
                       step="0.1"
                       defaultValue="0.7"
                       className="bg-secondary"
                     />
                     <div className="flex justify-between text-xs text-muted-foreground">
                       <span>Focused</span>
                       <span>Balanced</span>
                       <span>Creative</span>
                     </div>
                   </div>

                   <div className="space-y-2">
                     <Label htmlFor="max-tokens">Max Response Length</Label>
                     <Select defaultValue="2048">
                       <SelectTrigger className="bg-secondary border-0">
                         <SelectValue />
                       </SelectTrigger>
                       <SelectContent>
                         <SelectItem value="512">Short (512 tokens)</SelectItem>
                         <SelectItem value="1024">Medium (1024 tokens)</SelectItem>
                         <SelectItem value="2048">Long (2048 tokens)</SelectItem>
                         <SelectItem value="4096">Very Long (4096 tokens)</SelectItem>
                       </SelectContent>
                     </Select>
                   </div>
                </CardContent>
              </Card>

            </TabsContent>

            <TabsContent value="knowledge" className="space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Globe className="w-5 h-5" />
                    Global Knowledge Base
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <p className="text-sm text-muted-foreground">
                    Upload documents that will be available to all users and conversations.
                  </p>
                  <div className="border-2 border-dashed border-border rounded-lg p-6 text-center">
                    <Upload className="w-8 h-8 mx-auto mb-2 text-muted-foreground" />
                    <p className="text-sm text-muted-foreground mb-3">
                      Drag and drop files or click to upload
                    </p>
                    <p className="text-xs text-muted-foreground mb-3">
                      Supported: PDF, DOC, TXT, MD (Max 10MB each)
                    </p>
                    <Button
                      variant="outline"
                      disabled={!user || !user.is_staff || uploadingGlobal}
                      onClick={async () => {
                        if (!user || !user.is_staff) {
                          toast({ title: 'Forbidden', description: 'Only staff can upload global documents.', variant: 'destructive' });
                          return;
                        }
                        setUploadingGlobal(true);
                        const picker = document.createElement('input');
                        picker.type = 'file';
                        picker.multiple = false;
                        picker.onchange = async () => {
                          try {
                            const file = picker.files?.[0];
                            if (!file) return;
                            await api.uploadDoc({ file, scope: 'global', metadata: {}, tags: [] });
                            toast({ title: 'Upload started', description: 'Ingestion job queued for global doc.' });
                            await refreshDocs();
                          } catch (e: any) {
                            const msg = e?.message || 'Unknown error';
                            toast({ title: msg === 'admin_only' ? 'Forbidden' : 'Upload failed', description: msg, variant: 'destructive' });
                          } finally {
                            setUploadingGlobal(false);
                          }
                        };
                        picker.click();
                      }}
                    >
                      <Upload className="w-4 h-4 mr-2" />
                      {uploadingGlobal ? 'Uploading...' : 'Upload Global Documents'}
                    </Button>
                  </div>
                  
                  <div className="space-y-2">
                    <Label>Uploaded Global Documents</Label>
                    {globalFiles.length === 0 ? (
                      <div className="bg-secondary rounded-lg p-3 text-sm text-muted-foreground">No global documents uploaded yet</div>
                    ) : (
                      <div className="space-y-2">
                        {globalFiles.map((d) => (
                          <div key={d.id} className="bg-secondary rounded-lg p-3 text-sm flex items-center justify-between">
                            <div>
                              <div className="font-medium">{d.title || d.id}</div>
                              <div className="text-xs text-muted-foreground">{new Date(d.created_at).toLocaleString()} · status: {d.status}</div>
                            </div>
                            <div className="flex items-center gap-2">
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={!user || !user.is_staff}
                                onClick={async () => {
                                  try {
                                    const res = await api.reindexDoc(d.id);
                                    const msg = (res as any)?.job_id ? 'Reindex started' : 'Reindex requested';
                                    toast({ title: msg, description: 'Reindexing will refresh the vector store entry.' });
                                  } catch (e: any) {
                                    toast({ title: 'Reindex failed', description: e?.message || 'Unknown error', variant: 'destructive' });
                                  } finally {
                                    await refreshDocs();
                                  }
                                }}
                              >
                                <ListChecks className="w-4 h-4" />
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={async () => {
                                  try {
                                    await api.deleteDoc(d.id);
                                    toast({ title: 'Deleted', description: 'Document deletion requested.' });
                                    await refreshDocs();
                                  } catch (e: any) {
                                    toast({ title: 'Delete failed', description: e?.message || 'Unknown error', variant: 'destructive' });
                                  }
                                }}
                              >
                                <Trash2 className="w-4 h-4" />
                              </Button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <User className="w-5 h-5" />
                    Personal Knowledge Base
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <p className="text-sm text-muted-foreground">
                    Upload documents that will be available only to your conversations.
                  </p>
                  <div className="border-2 border-dashed border-border rounded-lg p-6 text-center">
                    <Upload className="w-8 h-8 mx-auto mb-2 text-muted-foreground" />
                    <p className="text-sm text-muted-foreground mb-3">
                      Drag and drop files or click to upload
                    </p>
                    <p className="text-xs text-muted-foreground mb-3">
                      Supported: PDF, DOC, TXT, MD (Max 10MB each)
                    </p>
                    <Button
                      variant="outline"
                      disabled={!user || uploadingPersonal}
                      onClick={async () => {
                        try {
                          setUploadingPersonal(true);
                          const picker = document.createElement('input');
                          picker.type = 'file';
                          picker.multiple = false;
                          picker.onchange = async () => {
                            const file = picker.files?.[0];
                            if (!file) return;
                            await api.uploadDoc({ file, scope: 'personal', metadata: {}, tags: [] });
                            toast({ title: 'Upload started', description: 'Ingestion job queued for personal doc.' });
                            await refreshDocs();
                            setUploadingPersonal(false);
                          };
                          picker.click();
                        } catch (e: any) {
                          setUploadingPersonal(false);
                          toast({ title: 'Upload failed', description: e?.message || 'Unknown error', variant: 'destructive' });
                        }
                      }}
                    >
                      <Upload className="w-4 h-4 mr-2" />
                      {uploadingPersonal ? 'Uploading...' : 'Upload Personal Documents'}
                    </Button>
                  </div>
                  
                  <div className="space-y-2">
                    <Label>Uploaded Personal Documents</Label>
                    {personalFiles.length === 0 ? (
                      <div className="bg-secondary rounded-lg p-3 text-sm text-muted-foreground">No personal documents uploaded yet</div>
                    ) : (
                      <div className="space-y-2">
                        {personalFiles.map((d) => (
                          <div key={d.id} className="bg-secondary rounded-lg p-3 text-sm flex items-center justify-between">
                            <div>
                              <div className="font-medium">{d.title || d.id}</div>
                              <div className="text-xs text-muted-foreground">{new Date(d.created_at).toLocaleString()} · status: {d.status}</div>
                            </div>
                            <div className="flex items-center gap-2">
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={async () => {
                                  try {
                                    const res = await api.reindexDoc(d.id);
                                    const msg = (res as any)?.job_id ? 'Reindex started' : 'Reindex requested';
                                    toast({ title: msg, description: 'Reindexing will refresh the vector store entry.' });
                                  } catch (e: any) {
                                    toast({ title: 'Reindex failed', description: e?.message || 'Unknown error', variant: 'destructive' });
                                  } finally {
                                    await refreshDocs();
                                  }
                                }}
                              >
                                <ListChecks className="w-4 h-4" />
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={async () => {
                                  try {
                                    await api.deleteDoc(d.id);
                                    toast({ title: 'Deleted', description: 'Document deletion requested.' });
                                    await refreshDocs();
                                  } catch (e: any) {
                                    toast({ title: 'Delete failed', description: e?.message || 'Unknown error', variant: 'destructive' });
                                  }
                                }}
                              >
                                <Trash2 className="w-4 h-4" />
                              </Button>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <Separator />

                  <div className="space-y-3">
                    <Label>Knowledge Base Settings</Label>
                    <div className="flex items-center justify-between">
                      <Label htmlFor="auto-index" className="text-sm">Auto-index new documents</Label>
                      <Switch id="auto-index" defaultChecked />
                    </div>
                    <div className="flex items-center justify-between">
                      <Label htmlFor="semantic-search" className="text-sm">Enable semantic search</Label>
                      <Switch id="semantic-search" defaultChecked />
                    </div>
                  </div>
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="chat" className="space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle>Chat Preferences</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="flex items-center justify-between">
                    <Label htmlFor="auto-save">Auto-save chats</Label>
                    <Switch id="auto-save" defaultChecked />
                  </div>
                  
                  <div className="flex items-center justify-between">
                    <Label htmlFor="message-sound">Message sounds</Label>
                    <Switch id="message-sound" />
                  </div>

                  <div className="flex items-center justify-between">
                    <Label htmlFor="typing-indicator">Show typing indicator</Label>
                    <Switch id="typing-indicator" defaultChecked />
                  </div>

                   <div className="space-y-2">
                     <Label htmlFor="max-messages">Max messages per chat</Label>
                     <Select defaultValue="100">
                       <SelectTrigger className="bg-secondary border-0">
                         <SelectValue />
                       </SelectTrigger>
                       <SelectContent>
                         <SelectItem value="50">50 messages</SelectItem>
                         <SelectItem value="100">100 messages</SelectItem>
                         <SelectItem value="200">200 messages</SelectItem>
                         <SelectItem value="unlimited">Unlimited</SelectItem>
                       </SelectContent>
                     </Select>
                   </div>

                   <Separator />

                   <div className="space-y-3">
                     <Label>Message Features</Label>
                     <div className="flex items-center justify-between">
                       <Label htmlFor="message-reactions" className="text-sm">Enable message reactions</Label>
                       <Switch id="message-reactions" defaultChecked />
                     </div>
                     <div className="flex items-center justify-between">
                       <Label htmlFor="message-editing" className="text-sm">Allow message editing</Label>
                       <Switch id="message-editing" defaultChecked />
                     </div>
                     <div className="flex items-center justify-between">
                       <Label htmlFor="code-highlighting" className="text-sm">Syntax highlighting</Label>
                       <Switch id="code-highlighting" defaultChecked />
                     </div>
                   </div>
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="appearance" className="space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle>Theme Settings</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="space-y-2">
                    <Label htmlFor="theme-select">Color Theme</Label>
                    <Select defaultValue="dark">
                      <SelectTrigger className="bg-secondary border-0">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="dark">Dark Mode</SelectItem>
                        <SelectItem value="light">Light Mode</SelectItem>
                        <SelectItem value="auto">System Default</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="font-size">Font Size</Label>
                    <Select defaultValue="medium">
                      <SelectTrigger className="bg-secondary border-0">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="small">Small</SelectItem>
                        <SelectItem value="medium">Medium</SelectItem>
                        <SelectItem value="large">Large</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="density">Interface Density</Label>
                    <Select defaultValue="comfortable">
                      <SelectTrigger className="bg-secondary border-0">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="compact">Compact</SelectItem>
                        <SelectItem value="comfortable">Comfortable</SelectItem>
                        <SelectItem value="spacious">Spacious</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <Separator />

                  <div className="space-y-3">
                    <Label>Visual Options</Label>
                    <div className="flex items-center justify-between">
                      <Label htmlFor="animations" className="text-sm">Enable animations</Label>
                      <Switch id="animations" defaultChecked />
                    </div>
                    <div className="flex items-center justify-between">
                      <Label htmlFor="blur-effects" className="text-sm">Blur effects</Label>
                      <Switch id="blur-effects" defaultChecked />
                    </div>
                    <div className="flex items-center justify-between">
                      <Label htmlFor="high-contrast" className="text-sm">High contrast mode</Label>
                      <Switch id="high-contrast" />
                    </div>
                  </div>
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="advanced" className="space-y-6">
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Shield className="w-5 h-5" />
                    API Configuration
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="space-y-2">
                    <Label htmlFor="api-endpoint">API Endpoint</Label>
                    <Input
                      id="api-endpoint"
                      placeholder="https://api.openai.com/v1"
                      className="bg-secondary border-0"
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="api-key">API Key</Label>
                    <Input
                      id="api-key"
                      type="password"
                      placeholder="sk-..."
                      className="bg-secondary border-0"
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="organization">Organization ID (Optional)</Label>
                    <Input
                      id="organization"
                      placeholder="org-..."
                      className="bg-secondary border-0"
                    />
                  </div>

                  <div className="space-y-2">
                    <Label htmlFor="request-timeout">Request Timeout (seconds)</Label>
                    <Select defaultValue="30">
                      <SelectTrigger className="bg-secondary border-0">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="15">15 seconds</SelectItem>
                        <SelectItem value="30">30 seconds</SelectItem>
                        <SelectItem value="60">60 seconds</SelectItem>
                        <SelectItem value="120">120 seconds</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>

                  <Button variant="outline" className="w-full">
                    Test Connection
                  </Button>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <ListChecks className="w-5 h-5" />
                    Diagnostics: Vector Store Files
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex items-center gap-2">
                    <Select defaultValue={diagScope} onValueChange={(v) => setDiagScope(v as any)}>
                      <SelectTrigger className="bg-secondary border-0 w-40">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="personal">Personal</SelectItem>
                        <SelectItem value="global">Global</SelectItem>
                      </SelectContent>
                    </Select>
                    <Button variant="outline" onClick={() => refreshDiagnostics(diagScope)} disabled={diagLoading}>
                      {diagLoading ? 'Loading…' : 'Refresh'}
                    </Button>
                  </div>

                  {diagData?.vector_store_id && (
                    <div className="text-xs text-muted-foreground">Store: {diagData.vector_store_id}</div>
                  )}

                  <div className="space-y-2">
                    {diagData.files?.length ? (
                      diagData.files.map((f) => (
                        <div key={f.id} className="bg-secondary rounded-lg p-3 text-sm flex items-center justify-between">
                          <div className="truncate">
                            <div className="font-medium truncate">{f.id}</div>
                            {f.status && <div className="text-xs text-muted-foreground">status: {f.status}</div>}
                          </div>
                        </div>
                      ))
                    ) : (
                      <div className="bg-secondary rounded-lg p-3 text-sm text-muted-foreground">No files</div>
                    )}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Database className="w-5 h-5" />
                    Privacy & Security
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="flex items-center justify-between">
                    <Label htmlFor="data-retention" className="text-sm">Store conversations locally</Label>
                    <Switch id="data-retention" defaultChecked />
                  </div>
                  
                  <div className="flex items-center justify-between">
                    <Label htmlFor="analytics" className="text-sm">Send usage analytics</Label>
                    <Switch id="analytics" />
                  </div>

                  <div className="flex items-center justify-between">
                    <Label htmlFor="crash-reports" className="text-sm">Send crash reports</Label>
                    <Switch id="crash-reports" defaultChecked />
                  </div>

                  <Separator />

                  <div className="space-y-2">
                    <Label htmlFor="session-timeout">Auto-logout after inactivity</Label>
                    <Select defaultValue="never">
                      <SelectTrigger className="bg-secondary border-0">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="15">15 minutes</SelectItem>
                        <SelectItem value="30">30 minutes</SelectItem>
                        <SelectItem value="60">1 hour</SelectItem>
                        <SelectItem value="never">Never</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Data Management</CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid grid-cols-2 gap-2">
                    <Button variant="outline">
                      Export Chats
                    </Button>
                    <Button variant="outline">
                      Import Chats
                    </Button>
                  </div>
                  
                  <Button variant="outline" className="w-full">
                    Export Knowledge Base
                  </Button>
                  
                  <Button variant="outline" className="w-full">
                    Backup All Settings
                  </Button>

                  <Separator />

                  <div className="space-y-2">
                    <Label className="text-destructive">Danger Zone</Label>
                    <Button variant="destructive" className="w-full">
                      Clear All Conversations
                    </Button>
                    <Button variant="destructive" className="w-full">
                      Reset All Settings
                    </Button>
                    <Button variant="destructive" className="w-full">
                      Delete Account Data
                    </Button>
                  </div>
                </CardContent>
              </Card>
            </TabsContent>
            </Tabs>
          </div>
        </div>
      </div>
    </div>
  );
};