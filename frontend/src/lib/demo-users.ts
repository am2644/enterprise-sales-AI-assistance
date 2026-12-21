export interface DemoUser {
  key: string;
  badge: string;
  username: string;
  password: string;
  fullName: string;
  roleLabel: string;
  branch: string;
  scope: string;
}

export const DEMO_USERS: DemoUser[] = [
  {
    key: "sales_tehran",
    badge: "کاربر ۱",
    username: "sales_tehran",
    password: "TehranSales@123",
    fullName: "کارشناس فروش تهران",
    roleLabel: "کارشناس فروش",
    branch: "تهران",
    scope: "مجاز به گزارش، ثبت و ابطال پیش‌فاکتور",
  },
  {
    key: "analyst_tehran",
    badge: "کاربر ۲",
    username: "analyst_tehran",
    password: "TehranAnalyst@123",
    fullName: "تحلیلگر تهران",
    roleLabel: "تحلیلگر",
    branch: "تهران",
    scope: "فقط گزارش و مشاهده",
  },
  {
    key: "sales_isfahan",
    badge: "کاربر ۳",
    username: "sales_isfahan",
    password: "IsfahanSales@123",
    fullName: "کارشناس فروش اصفهان",
    roleLabel: "کارشناس فروش",
    branch: "اصفهان",
    scope: "شعبه اصفهان — گزارش، ثبت و ابطال",
  },
];
