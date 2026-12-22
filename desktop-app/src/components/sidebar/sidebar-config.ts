import {
  ChartColumn,
  Database,
  MessagesSquare,
  Package,
  Settings,
  Plus,
} from "lucide-react";

export const sidebarItems = [
  { label: "Chats", icon: MessagesSquare, href: "/chats" },
  { label: "Data", icon: Database, href: "/data" },
  { label: "Artifacts", icon: Package, href: "/artifacts" },
  { label: "Usage", icon: ChartColumn, href: "/usage" },
];

export const sidebarBottomItems = [
  { label: "Settings", icon: Settings, href: "/settings" },
];

export const newAnalysis = {
  label: "New Analysis",
  icon: Plus,
};
