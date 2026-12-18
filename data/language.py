from urllib.parse import urlencode

from flask import current_app, g, redirect, request


LANGUAGES = {"en": "English", "zh-Hant": "繁體中文"}
LANGUAGE_COOKIE = "jewelry_language"
ZH = {
    "Jewellery studio": "珠寶工作室",
    "Main navigation": "主選單",
    "Language": "語言",
    "Catalogue": "商品目錄",
    "Bespoke": "訂製服務",
    "Cookie notice": "Cookie 通知",
    "We use essential cookies for your cart, form security and staff sign-in.": "本站使用必要的 Cookie 記住購物車、保護表單及維持員工登入。",
    "Got it": "明白",
    "Cookies": "Cookie 設定",
    "Business Registration No.": "商業登記號碼",
    "The live storefront uses the company details from the business registration certificate. The legal name and address below apply to local previews.": "正式網站採用商業登記證上的公司資料。下方的公司名稱及地址只用於本機預覽。",
    "A session cookie remembers your cart, secures forms and keeps staff signed in. Preference cookies remember your language and whether you dismissed this notice for up to 180 days.": "工作階段 Cookie 會記住你的購物車、保護表單及維持員工登入。偏好設定 Cookie 會記住你選擇的語言及是否關閉此通知，最長 180 天。",
    "Show cookie notice again": "重新顯示 Cookie 通知",
    "Bespoke watches & jewellery": "腕錶及珠寶訂製",
    "Tell us what you have in mind. We’ll discuss the design with you, then provide a quote and an estimated production time.": "歡迎分享你的構思。我們會與你商討設計，並提供報價及預計製作時間。",
    "Three watches with leather straps, a ring, a necklace and a bracelet": "三款皮革錶帶腕錶、一枚戒指、一條項鍊和一條手鏈",
    "Design ideas for bespoke orders": "訂製款式參考",
    "Explore design ideas": "欣賞設計款式",
    "Bespoke gallery": "訂製作品集",
    "Design concepts for a custom piece. Choose an example to start your enquiry.": "從設計構思汲取靈感，選擇喜歡的款式開始查詢訂製。",
    "I’d like to discuss a custom piece inspired by the {name}.": "我想以「{name}」為靈感，商討訂製一件作品。",
    "Meridian watch": "子午腕錶",
    "Contour ring": "流線戒指",
    "Fold cuff": "摺影手鐲",
    "Ivory Step watch": "象牙白階紋腕錶",
    "Meridian dial": "子午腕錶的錶盤",
    "Meridian on the wrist": "子午腕錶佩戴示範",
    "Contour in gold": "金色流線",
    "Fold in silver": "銀色摺影",
    "Fold on the wrist": "摺影手鐲佩戴示範",
    "Contour sketch": "流線戒指草圖",
    "Green-dial watch on a walnut workbench": "胡桃木工作枱上的綠色錶盤腕錶",
    "A woman wearing a sculptural gold-tone ring": "佩戴立體金色戒指的女士",
    "Folded silver-tone cuff on olive velvet": "橄欖綠絲絨上的銀色摺影手鐲",
    "Close-up of a sea-green dial in a rounded steel case": "圓角鋼錶殼及海綠色錶盤特寫",
    "A man in charcoal tailoring wearing the green-dial watch": "身穿炭灰色西裝、佩戴綠色錶盤腕錶的男士",
    "Open wave-shaped gold-tone ring on burgundy velvet": "酒紅色絲絨上的金色波浪開口戒指",
    "Open silver-tone cuff with a diagonal fold on dark stone": "深色石面上帶斜向摺線的銀色開口手鐲",
    "A woman in ivory silk wearing the folded cuff": "身穿象牙白絲質衣服、佩戴摺影手鐲的女士",
    "Gold-tone ring beside its pencil outline": "金色戒指與旁邊的鉛筆草圖",
    "A man adjusting a slim rectangular watch with an ivory dial": "正在調整象牙白錶盤纖薄長方形腕錶的男士",
    "Browse all pieces": "瀏覽款式",
    "Ask about a custom piece": "查詢訂製",
    "View all": "查看全部",
    "Send enquiry": "提交查詢",
    "Catalogue categories": "商品分類",
    "All pieces": "全部款式",
    "Jewellery": "珠寶",
    "Watches": "腕錶",
    "No products in this category yet.": "此分類暫無商品。",
    "Buy": "購買",
    "Buy {name}": "購買{name}",
    "Cart": "購物車",
    "Your cart is empty.": "你的購物車暫無商品。",
    "Your cart is full.": "購物車已滿。",
    "Your cart was updated to reflect current availability.": "購物車已按目前庫存更新。",
    "This piece is no longer available.": "這件商品已無現貨。",
    "Your cart has the maximum available quantity for this piece.": "購物車內這件商品的數量已達現有庫存上限。",
    "Quantity": "數量",
    "Quantity for {name}": "{name}的數量",
    "Decrease quantity for {name}": "減少{name}的購買數量",
    "Increase quantity for {name}": "增加{name}的購買數量",
    "Online payment is not available yet.": "暫未提供網上付款。",
    "Remove": "移除",
    "Remove {name}": "移除{name}",
    "Continue shopping": "繼續選購",
    "{price} each": "每件 {price}",
    "Subtotal": "貨品小計",
    "Stock quantity": "庫存數量",
    "Enter a stock quantity from 0 to 9,999.": "請輸入 0 至 9,999 之間的庫存數量。",
    "Bespoke and product enquiries": "訂製及款式查詢",
    "Share your idea for a bespoke piece, or ask us about a watch or a piece of jewellery in the catalogue.": "歡迎分享你的訂製構思。如想了解某款腕錶或首飾，也可以在此查詢。",
    "Enquiry details": "查詢內容",
    "Enquiry received. We’ll contact you using the details you provided.": "已收到你的查詢。我們會按你提供的聯絡方式與你聯絡。",
    "I’d like to know more about {name}.": "我想了解「{name}」的詳情。",
    "Name": "姓名",
    "Phone or email": "電話或電郵",
    "Description": "說明",
    "Enter {field} (up to {limit} characters).": "請填寫「{field}」（最多 {limit} 字元）。",
    "Staff sign-in": "員工登入",
    "Username": "使用者名稱",
    "Password": "密碼",
    "Sign in": "登入",
    "Invalid username or password.": "使用者名稱或密碼不正確。",
    "Administration": "管理",
    "Order journal": "訂單紀錄",
    "Products": "商品",
    "Store settings": "店舖設定",
    "Sign out": "登出",
    "Enquiries and orders": "查詢與訂單",
    "Add order": "新增訂單",
    "Order list": "訂單列表",
    "Order pages": "訂單分頁",
    "Previous page": "上一頁",
    "Next page": "下一頁",
    "Page {page} of {total}": "第 {page} 頁，共 {total} 頁",
    "Number": "編號",
    "Customer": "客戶",
    "Source": "來源",
    "Status": "狀態",
    "Due date": "交付日期",
    "Website": "網站",
    "Manual": "手動輸入",
    "There are no orders yet.": "暫無訂單。",
    "Order": "訂單",
    "Contact": "聯絡方式",
    "Changes saved.": "已儲存變更。",
    "Total": "總額",
    "Deposit": "訂金",
    "Save": "儲存",
    "New enquiry": "新查詢",
    "Quote pending": "報價待確認",
    "In progress": "製作中",
    "Ready": "可以交付",
    "Completed": "已完成",
    "Cancelled": "已取消",
    "Edit product": "編輯商品",
    "Add product": "新增商品",
    "View product page": "查看商品頁",
    "Product saved.": "已儲存商品。",
    "English name": "英文名稱",
    "English description": "英文說明",
    "Traditional Chinese name": "繁體中文名稱",
    "Traditional Chinese description": "繁體中文說明",
    "Optional. The English text is shown if these fields are empty.": "選填。如未填寫，將顯示英文內容。",
    "Category": "分類",
    "Select a category": "選擇分類",
    "Price": "價格",
    "Photo": "照片",
    "No photo": "無照片",
    "Visibility": "顯示設定",
    "Visible": "顯示",
    "Hidden": "隱藏",
    "Product list": "商品列表",
    "There are no products yet.": "暫無商品。",
    "Settings saved.": "已儲存設定。",
    "Studio name": "工作室名稱",
    "Legal entity name": "登記公司名稱",
    "Logo": "標誌",
    "Use studio name": "顯示工作室名稱",
    "Select an existing logo file.": "請選擇現有的標誌檔案。",
    "Phone": "電話",
    "Address": "地址",
    "Opening hours": "營業時間",
    "Enter an amount with up to two decimal places.": "請輸入金額，最多兩位小數。",
    "Select an order status.": "請選擇訂單狀態。",
    "Enter a valid date.": "請輸入有效日期。",
    "The deposit cannot exceed the total.": "訂金不可超過總額。",
    "Select an existing photo.": "請選擇一張現有照片。",
    "Select a visibility option.": "請選擇顯示設定。",
    "{field} must be at most {limit} characters.": "「{field}」不可超過 {limit} 字元。",
    "Page not found": "找不到頁面",
    "Request could not be completed": "未能完成請求",
    "This form is too large to send.": "表格內容太長，無法提交。",
    "Your first enquiry was received. Submit this form to send a new enquiry with your edits.": "我們已收到你第一次提交的查詢。如要以修改後的資料另發查詢，請提交這份表格。",
    "This record has changed. Reopen it before saving.": "這筆記錄已更新。請重新開啟後再儲存。",
    "Reopen record": "重新開啟記錄",
    "We need these details to reply to your enquiry. Our staff and hosting providers may handle them for this purpose.": "我們需要這些資料才能回覆你的查詢。工作室人員及網站寄存服務供應商可能會為此處理這些資料。",
    "To request access to or correction of your data, email": "如需查閱或更正你的個人資料，請電郵至",
    "Back to the homepage": "返回首頁",
}


def translate(message):
    return ZH.get(message, message) if g.get("language") == "zh-Hant" else message


def language_url(language=None):
    args = [(key, value) for key, value in request.args.items(multi=True) if key != "lang"]
    if language is not None:
        args.append(("lang", language))
    path = "/" + request.path.lstrip("/")
    return f"{path}?{urlencode(args)}" if args else path


def select_language():
    selected = request.cookies.get(LANGUAGE_COOKIE)
    g.language = selected if selected in LANGUAGES else "en"
    language = request.args.get("lang")
    if request.method == "GET" and request.endpoint not in {None, "static"} and language in LANGUAGES:
        response = redirect(language_url(), code=303)
        response.set_cookie(
            LANGUAGE_COOKIE, language, max_age=180 * 24 * 60 * 60, httponly=True,
            secure=current_app.config["SESSION_COOKIE_SECURE"], samesite="Lax",
        )
        response.cache_control.no_store = True
        return response


def product_text(item, field):
    chinese = f"{field}_zh"
    if g.get("language") == "zh-Hant" and item[chinese]:
        return item[chinese]
    return item[field]
