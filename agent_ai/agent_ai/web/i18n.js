/* UI translations only. Source records, user requests, AI prose, and logs are excluded. */
(() => {
  'use strict';
  const vi = {
    'Agent Workspace': 'Không gian làm việc AI',
    'Collect data': 'Thu thập dữ liệu', 'Analyze data': 'Phân tích dữ liệu',
    'Recent tasks': 'Tác vụ gần đây', 'Filter activity log': 'Lọc nhật ký hoạt động', 'Search records': 'Tìm bản ghi',
    'Analysis mode': 'Cách phân tích', 'Result views': 'Các dạng kết quả',
    'Workspace': 'Không gian làm việc', 'Language': 'Ngôn ngữ',
    'Skip to workspace': 'Chuyển đến nội dung chính',
    'Collection workspace': 'Thu thập dữ liệu', 'Analysis workspace': 'Phân tích dữ liệu',
    'From website to usable data.': 'Từ trang web đến dữ liệu hữu ích.',
    'A clear question. A useful report.': 'Câu hỏi rõ ràng. Báo cáo hữu ích.',
    'Add a website and describe what you want to collect. We will take it from there.': 'Thêm trang web và mô tả dữ liệu bạn cần. Theo dõi tiến trình và xem kết quả ngay tại đây.',
    'Choose your data, tell us what you need, and bring the findings together.': 'Chọn nguồn dữ liệu, mô tả điều bạn cần tìm hiểu và xem báo cáo tổng hợp.',
    'How it works': 'Các bước thực hiện', 'Choose data': 'Chọn dữ liệu', 'Describe the task': 'Nhập yêu cầu', 'Review results': 'Xem kết quả',
    'New collection': 'Thu thập mới', '1. Website links': '1. Đường dẫn trang web',
    '2. What do you want to collect?': '2. Bạn muốn lấy dữ liệu gì?',
    '(one per line)': '(mỗi dòng một link)', '(optional)': '(không bắt buộc)', '(synced)': '(đã đồng bộ)',
    '(synced with AI Connection)': '(dùng kết nối AI đã chọn)', 'Load sample URL': 'Dùng ví dụ mẫu',
    'Extraction instructions': 'Dữ liệu cần thu thập', 'Extraction mode': 'Cách lấy dữ liệu',
    'Extract book title, price, rating, and availability': 'Ví dụ: lấy tên sách, giá, đánh giá và tình trạng còn hàng',
    'More settings': 'Thiết lập nâng cao', 'Maximum pages': 'Số trang tối đa', 'Maximum items': 'Số bản ghi tối đa',
    'Unlimited': 'Không giới hạn', 'Total timeout (s)': 'Thời gian chờ tối đa (giây)',
    'Page timeout (ms)': 'Thời gian chờ mỗi trang (ms)', 'AI model': 'Model AI',
    'The page limit controls collection size, not the date range.': 'Số trang giới hạn lượng dữ liệu thu thập, không quyết định khoảng ngày.',
    'Start scraping': 'Bắt đầu thu thập', 'Run analysis': 'Bắt đầu phân tích',
    'Stop current task': 'Dừng tác vụ', 'You can stop the task at any time.': 'Bạn có thể dừng tác vụ bất cứ lúc nào.',
    'Preparing request...': 'Đang chuẩn bị yêu cầu...', 'Task in progress...': 'Tác vụ đang chạy...',
    'Storage and saved sessions': 'Bộ nhớ và phiên đăng nhập', 'Clear cache and profiles': 'Xóa bộ nhớ đệm và phiên đăng nhập',
    'Clear scraper cache and profiles': 'Xóa bộ nhớ đệm và phiên thu thập',
    'Clear your saved sign-in sessions and remembered origin approvals. Exported reports are retained.': 'Xóa phiên đăng nhập và các địa chỉ đã cho phép. Các báo cáo đã xuất vẫn được giữ lại.',
    'Clears embedded scraper sessions and saved origin approvals shared with CLI/SDK. Reports, uploads, and configuration are kept.': 'Xóa phiên thu thập và các địa chỉ đã cho phép. Giữ lại báo cáo, tệp đã tải lên và cấu hình.',
    '1. Choose your data': '1. Chọn dữ liệu', '2. What would you like to find out?': '2. Bạn muốn tìm hiểu điều gì?',
    '3. Choose your results': '3. Chọn kết quả cần nhận', 'Saved data': 'Dữ liệu đã lưu', 'Website': 'Trang web', 'Upload a file': 'Tải tệp lên',
    'Website link': 'Đường dẫn trang web', 'Add website': 'Thêm trang web',
    'Add a website directly, or open collection settings for more control.': 'Thêm link trực tiếp, hoặc mở cấu hình thu thập để tùy chỉnh.',
    'Website added. You can now describe your analysis below.': 'Đã thêm trang web. Hãy nhập yêu cầu phân tích bên dưới.',
    'This website is already in your data sources.': 'Trang web này đã có trong nguồn dữ liệu.',
    'Describe your question, the date range, and the results you want.': 'Mô tả câu hỏi, khoảng thời gian và kết quả bạn muốn nhận.',
    'E.g. collect product names, prices, ratings, and source links. Leave blank to collect the main content.': 'Ví dụ: lấy tên sản phẩm, giá, đánh giá và link nguồn. Để trống nếu muốn lấy nội dung chính.',
    'Enter a valid website link starting with https:// or http://.': 'Nhập link trang web hợp lệ, bắt đầu bằng https:// hoặc http://.',
    'Enter valid website links starting with https:// or http://, one per line.': 'Nhập link hợp lệ bắt đầu bằng https:// hoặc http://, mỗi link một dòng.',
    'Use a previous collection': 'Dùng dữ liệu đã thu thập', 'Or enter a file path': 'Hoặc nhập đường dẫn tệp',
    'No saved collections yet. Add a website or upload a file to get started.': 'Chưa có dữ liệu đã lưu. Hãy thêm trang web hoặc tải tệp lên để bắt đầu.',
    'Review repair diff and tests': 'Xem thay đổi và kết quả kiểm thử',
    'Apply reviewed patch to project': 'Áp dụng bản sửa đã duyệt vào dự án', 'Patch applied': 'Đã áp dụng bản sửa',
    'File or folder paths (one per line)': 'Đường dẫn tệp hoặc thư mục (mỗi dòng một đường dẫn)',
    'Refresh list': 'Tải lại danh sách', 'Browse server folders...': 'Chọn thư mục trên máy chủ...',
    'Browse server files...': 'Chọn tệp trên máy chủ...', 'Upload files...': 'Chọn tệp tải lên...',
    'Upload local files (': 'Tải tệp từ máy của bạn (',
    'Files are loaded into the processing buffer with': 'Mỗi bản ghi sẽ được gắn thông tin nguồn', 'provenance.': 'để đối chiếu.',
    'Configure scraping tasks': 'Cấu hình thu thập', 'Add scraping tasks to collect data before analysis.': 'Tùy chỉnh cách lấy dữ liệu trước khi phân tích.',
    '+ Add scraping task': '+ Cấu hình thu thập', 'Add to data sources': 'Thêm nguồn dữ liệu',
    'No scraping tasks configured. Select': 'Chưa có tác vụ thu thập. Chọn',
    'to set URLs, authentication, pagination, and extraction mode.': 'để cấu hình link, đăng nhập và cách chuyển trang.',
    'Customize analysis tools': 'Tùy chọn công cụ phân tích', 'Start with a report and charts, or choose a preset below.': 'Bắt đầu với báo cáo và biểu đồ, hoặc chọn mẫu phù hợp bên dưới.',
    '{count} analysis tools selected.': 'Đã chọn {count} công cụ phân tích.',
    'Analysis skills': 'Chọn tất cả công cụ', 'Core skills': 'Công cụ cơ bản', 'Report only': 'Chỉ báo cáo',
    '+ Custom skill': '+ Công cụ riêng', 'Presets:': 'Mẫu nhanh:', 'Pricing & Market': 'Giá và thị trường',
    'Crash / Bug Triage': 'Phân tích lỗi', 'Executive Deck': 'Báo cáo trình chiếu', 'SEO & Strategy': 'SEO và nội dung',
    'Export formats:': 'Định dạng xuất:', 'HTML dashboard': 'Báo cáo tương tác', 'Enriched CSV': 'Dữ liệu CSV',
    'Reference project path': 'Thư mục dự án đối chiếu', 'Choose folder...': 'Chọn thư mục...',
    'Refresh models': 'Tải lại model', 'Auto': 'Tự động', 'LLM analysis': 'Phân tích bằng AI',
    'Deterministic': 'Tính toán trực tiếp', 'Numeric field for descriptive scenario bounds': 'Trường số để tính khoảng phân bố',
    'Choose one numeric field. Results summarize observed quartiles; they do not predict future values.': 'Chọn một trường dữ liệu dạng số. Kết quả mô tả phân bố đã quan sát, không dự đoán tương lai.',
    'Your next report starts here.': 'Báo cáo tiếp theo bắt đầu từ đây.', 'Your data, ready for the next step.': 'Dữ liệu sẵn sàng cho bước tiếp theo.',
    'Bring a website, a previous collection, or a file. We will organize the findings in one place.': 'Dùng một trang web, dữ liệu đã lưu hoặc tệp của bạn để tạo báo cáo tổng hợp.',
    'Collected records, source links, and downloadable files will appear here.': 'Bản ghi, đường dẫn nguồn và các tệp tải xuống sẽ xuất hiện tại đây.',
    'Choose a data source': 'Chọn nguồn dữ liệu', 'Add your website': 'Thêm trang web của bạn',
    'Paste a link, reuse saved data, or upload a file.': 'Dán link, dùng dữ liệu đã lưu hoặc tải tệp lên.',
    'One link or several, each on its own line.': 'Thêm một hoặc nhiều link, mỗi link một dòng.',
    'Describe what you need': 'Mô tả điều bạn cần',
    'Write naturally in English or Vietnamese. AI can help clarify the details.': 'Viết tự nhiên bằng tiếng Việt hoặc tiếng Anh. AI có thể giúp làm rõ yêu cầu.',
    'Run and review': 'Chạy và kiểm tra kết quả',
    'Exported files:': 'Các tệp đã xuất:',
    'Follow progress, inspect the results, and download your files.': 'Theo dõi tiến trình, kiểm tra kết quả và tải tệp về.',
    'Your original request stays available when you use AI review.': 'Bạn luôn có thể xem lại yêu cầu ban đầu khi sử dụng AI để làm rõ.',
    'Ready to start': 'Sẵn sàng bắt đầu', 'Preparing your request': 'Đang chuẩn bị yêu cầu', 'Task in progress': 'Tác vụ đang chạy',
    'Completed': 'Đã hoàn tất', 'Completed with notes': 'Đã hoàn tất, có lưu ý', 'Some results need review': 'Có kết quả cần kiểm tra lại',
    'Needs your attention': 'Cần bạn kiểm tra', 'Task stopped': 'Đã dừng tác vụ', 'The task timed out': 'Tác vụ đã hết thời gian chờ',
    'Reconnecting': 'Đang kết nối lại', 'Your approval is needed': 'Cần bạn cho phép', 'Sign in to continue': 'Đăng nhập để tiếp tục',
    'Activity log': 'Nhật ký hoạt động', 'Pipeline progress': 'Tiến trình thực hiện',
    '1. Collect data': '1. Thu thập', '2. Prepare data': '2. Chuẩn bị', '3. Plan analysis': '3. Lập kế hoạch',
    '4. Run skills': '4. Phân tích', '5. Check integrity': '5. Kiểm tra', '6. Publish reports': '6. Xuất báo cáo',
    'Pending': 'Đang chờ', 'Unique records': 'Bản ghi duy nhất', 'Skills completed': 'Công cụ đã chạy',
    'Integrity checks': 'Kiểm tra dữ liệu', 'Verified citations': 'Nguồn đã đối chiếu', 'Tokens / cost': 'Token / chi phí',
    'Items': 'Bản ghi', 'Pages': 'Trang', 'Duration': 'Thời gian', 'Tokens': 'Token', 'Estimated cost': 'Chi phí ước tính',
    'Live console': 'Tiến trình', 'Data preview': 'Dữ liệu', 'Raw JSON': 'JSON gốc', 'Pages and artifacts': 'Trang và tệp',
    'Skill results': 'Kết quả phân tích', 'Interactive charts': 'Biểu đồ', 'Overview and statistics': 'Tổng quan và thống kê',
    'Gaps and improvement backlog': 'Đề xuất cải thiện', 'Processed data (_meta)': 'Dữ liệu và nguồn',
    'Live progress and logs': 'Tiến trình và nhật ký', 'All stages and skills': 'Tất cả các bước', 'Clear logs': 'Xóa nhật ký',
    'Stage 1A: Data collection': 'Thu thập dữ liệu', 'Stage 1B: Data preparation': 'Chuẩn bị dữ liệu',
    'Stage 2: Analysis planning': 'Lập kế hoạch phân tích', 'Stage 3: Skill execution': 'Chạy công cụ', 'Stage 4: Integrity checks': 'Kiểm tra dữ liệu',
    'Executive summary': 'Tóm tắt kết quả', 'Stage 1 statistics (computed without an LLM)': 'Thống kê tính trực tiếp từ dữ liệu',
    'Field': 'Trường dữ liệu', 'Count': 'Số lượng', 'Min': 'Nhỏ nhất', 'Median': 'Trung vị', 'Mean': 'Trung bình', 'Max': 'Lớn nhất',
    'Key trends and signals (with source citations)': 'Xu hướng chính và nguồn đối chiếu',
    'Search records by keyword, category, sentiment, or source URL...': 'Tìm bản ghi theo từ khóa, danh mục hoặc nguồn...',
    'No data yet. Extracted records will appear here.': 'Chưa có dữ liệu. Các bản ghi sẽ xuất hiện ở đây sau khi thu thập.',
    'AI Connection': 'Kết nối AI', 'Close AI Connection': 'Đóng kết nối AI', 'Close': 'Đóng',
    'Connect an AI account and use it across Scraper and Analyst.': 'Kết nối một tài khoản AI để dùng chung cho thu thập và phân tích.',
    'AI provider': 'Nhà cung cấp AI', 'Checking connection...': 'Đang kiểm tra kết nối...',
    'Sign in with ChatGPT': 'Đăng nhập bằng ChatGPT', 'Sign in with Google': 'Đăng nhập bằng Google',
    'Refresh connection': 'Kiểm tra lại kết nối', 'Cancel sign-in': 'Hủy đăng nhập',
    'Continue sign-in in your browser': 'Tiếp tục đăng nhập trong trình duyệt',
    'Codex model': 'Model Codex', 'Gemini model': 'Model Gemini',
    'Automatic (Codex default)': 'Tự động (Codex mặc định)', 'Automatic (Gemini default)': 'Tự động (Gemini mặc định)',
    'Use as primary AI': 'Sử dụng AI này', 'Disable AI calls': 'Tạm tắt AI',
    'The selected provider manages sign-in credentials on this host. Usage follows your account limits. USD totals exclude account-plan usage. Applying a repair to your project still requires your confirmation.': 'Nhà cung cấp quản lý thông tin đăng nhập trên máy này. Mức sử dụng theo giới hạn tài khoản. Chi phí USD không bao gồm gói thuê bao. Mọi bản sửa dự án vẫn cần bạn duyệt trước khi áp dụng.',
    'Other connections': 'Các cách kết nối khác', 'Use existing API or local-model configuration': 'Dùng API hoặc model cục bộ đã cấu hình',
    'AI calls are disabled.': 'AI đang được tạm tắt.', 'AI calls disabled. Your AI accounts stay signed in on this host.': 'Đã tạm tắt AI. Tài khoản vẫn được đăng nhập trên máy này.',
    'Existing API or local-model configuration enabled.': 'Đã bật cấu hình API hoặc model cục bộ.',
    'Primary AI: existing API or local-model configuration.': 'AI đang dùng: cấu hình API hoặc model cục bộ.',
    'Let AI clarify my request': 'Nhờ AI làm rõ yêu cầu', 'Optional': 'Không bắt buộc',
    'Review with AI': 'Xem trước với AI', 'Restore original': 'Khôi phục bản gốc', 'Try again': 'Thử lại',
    'Reviewing...': 'Đang xem xét...', 'About AI review': 'Về bước làm rõ bằng AI',
    'Run without AI review': 'Dùng yêu cầu hiện tại', 'Your clarified request': 'Yêu cầu sau khi làm rõ',
    'What AI clarified': 'Những điều AI đã làm rõ', 'Original request': 'Yêu cầu ban đầu',
    'Assumptions': 'Các giả định', 'Limitations': 'Điều cần lưu ý', 'Clarification needed': 'Cần làm rõ thêm',
    'Auto-added skills': 'Kỹ năng tự động thêm', 'Auto-applied parameters': 'Tham số tự động áp dụng',
    'Apply': 'Áp dụng', 'Recommended skills': 'Kỹ năng đề xuất', 'Recommended parameters': 'Tham số đề xuất',
    'AI will clarify your request and recommend skills. Review the suggestions, then select Apply.': 'AI sẽ làm rõ yêu cầu và đề xuất kỹ năng phù hợp. Xem lại đề xuất rồi bấm Áp dụng.',
    'Review the clarified request and recommended skills, then select Apply.': 'Xem lại yêu cầu đã làm rõ và các kỹ năng đề xuất, rồi bấm Áp dụng.',
    'Clarified request and recommendations applied. You can edit them before running.': 'Đã áp dụng yêu cầu và các đề xuất. Bạn có thể chỉnh sửa trước khi chạy.',
    'Add your answers': 'Bổ sung câu trả lời', 'Add answers to my request': 'Thêm câu trả lời vào yêu cầu',
    'Answer this question...': 'Nhập câu trả lời...', 'Please answer each question before continuing.': 'Hãy trả lời các câu hỏi trước khi tiếp tục.',
    'Answers added. Run the task when you are ready.': 'Đã thêm câu trả lời vào yêu cầu. Bạn có thể bắt đầu khi sẵn sàng.',
    'AI review is off. Your current request will be used when you run.': 'Đã tắt bước làm rõ bằng AI. Tác vụ sẽ dùng yêu cầu hiện tại khi bạn bắt đầu.',
    'Your request will be clarified before running. You can review the changes first.': 'AI sẽ làm rõ yêu cầu trước khi chạy. Bạn có thể xem trước các thay đổi.',
    'Connect AI to get help clarifying your request.': 'Kết nối AI để được hỗ trợ làm rõ yêu cầu.', 'Connect AI': 'Kết nối AI',
    'AI review is not needed for this mode.': 'Chế độ này không cần bước làm rõ bằng AI.',
    'AI review is available on the local workbench.': 'Bước làm rõ bằng AI được hỗ trợ trên máy cục bộ.',
    'This uses the selected AI account. Each new request uses one AI call.': 'Sử dụng tài khoản AI đã chọn. Mỗi yêu cầu mới cần một lần gọi AI.',
    'AI is clarifying the request...': 'AI đang làm rõ yêu cầu...',
    'Request normalized. You can edit it before running.': 'Yêu cầu đã được làm rõ. Bạn có thể chỉnh sửa trước khi chạy.',
    'Update the request to answer the questions above, then run again.': 'Bổ sung câu trả lời bên dưới, sau đó bắt đầu lại.',
    'Inputs changed during normalization. Normalize the updated request again.': 'Bạn đã thay đổi yêu cầu trong lúc AI xử lý. Hãy xem trước lại yêu cầu mới.',
    'Inputs changed. Copy the original text below, or normalize the updated request.': 'Yêu cầu đã thay đổi. Bạn có thể sao chép bản gốc bên dưới hoặc nhờ AI xem lại.',
    'Original request restored. Turn off normalization to run it as written.': 'Đã khôi phục bản gốc. Tắt bước làm rõ bằng AI nếu muốn dùng nguyên văn.',
    'AI normalization timed out. Retry or turn off normalization.': 'AI chưa trả lời kịp. Hãy thử lại hoặc dùng yêu cầu hiện tại.',
    'AI normalization failed. Retry or turn off normalization.': 'Chưa thể làm rõ yêu cầu. Hãy thử lại hoặc dùng yêu cầu hiện tại.',
    'Clarification needed. Update the request using the questions in AI normalization.': 'Cần bổ sung câu trả lời trong phần làm rõ yêu cầu.',
    'AI normalization failed. Check the selected connection and retry, or turn off normalization.': 'Chưa thể làm rõ yêu cầu. Kiểm tra kết nối AI rồi thử lại, hoặc dùng yêu cầu hiện tại.',
    'AI returned an invalid normalization. Your original request is unchanged. Retry or turn off normalization.': 'Phản hồi AI chưa đúng định dạng. Yêu cầu gốc vẫn được giữ nguyên. Hãy thử lại hoặc dùng yêu cầu hiện tại.',
    'Select at least one data source: an existing scraping job, a new scraping task, or an uploaded file.': 'Thêm ít nhất một nguồn dữ liệu: trang web, dữ liệu đã lưu hoặc tệp tải lên.',
    'Select the Git reference project before preparing an isolated repair draft.': 'Chọn thư mục dự án Git trước khi tạo bản sửa thử nghiệm.',
    'Enter at least one target URL to add a scraping task.': 'Nhập ít nhất một link trang web để thêm nguồn dữ liệu.',
    'Collection settings': 'Cấu hình thu thập', 'Configure scraping task (': 'Cấu hình thu thập (',
    'Task name': 'Tên tác vụ', 'Target URLs (one per line)': 'Đường dẫn trang web (mỗi dòng một link)',
    'Pagination': 'Cách chuyển trang', 'Pagination mode': 'Cách chuyển trang',
    'Auto (LLM and cached CSS selectors)': 'Tự động (AI hoặc bộ chọn đã lưu)', 'Markdown only (no API key required)': 'Lưu nội dung Markdown (không cần AI)',
    'Structured LLM extraction': 'Dùng AI lấy dữ liệu có cấu trúc', 'CSS selectors (no API key required)': 'Dùng bộ chọn CSS (không cần AI)',
    'Timeout (s)': 'Thời gian chờ (giây)', 'Trusted sign-in origins (SSO)': 'Địa chỉ đăng nhập tin cậy (SSO)',
    'Trusted sign-in origins (optional)': 'Địa chỉ đăng nhập tin cậy (không bắt buộc)',
    'Enter only trusted origins, separated by commas. Google and Firebase SSO open a browser window for sign-in.': 'Chỉ nhập các địa chỉ bạn tin cậy, cách nhau bằng dấu phẩy. Đăng nhập Google hoặc Firebase sẽ mở cửa sổ trình duyệt.',
    'For SSO redirects, list only origins you trust. Separate multiple origins with commas.': 'Chỉ thêm địa chỉ đăng nhập bạn tin cậy. Phân cách các địa chỉ bằng dấu phẩy.',
    'Authentication mode': 'Cách đăng nhập', 'Authentication profile name': 'Tên phiên đăng nhập',
    'Auto / saved profile': 'Tự động / dùng phiên đã lưu', 'None (public pages)': 'Không cần (trang công khai)',
    'Profile': 'Phiên đã lưu', 'Interactive (open browser)': 'Mở trình duyệt để đăng nhập',
    'Run without a browser window (headless)': 'Chạy ẩn cửa sổ trình duyệt', 'Profile name': 'Tên phiên đăng nhập',
    'Automatic detection': 'Tự nhận diện', 'Auto (saved profile or sign-in)': 'Tự động dùng phiên cũ hoặc đăng nhập',
    'URL pattern ({page})': 'Mẫu URL ({page})', 'URL pattern': 'Mẫu URL', 'Next button selector': 'Bộ chọn nút sang trang',
    'Next button': 'Nút sang trang', 'Infinite scroll': 'Cuộn tải thêm', 'Single page': 'Chỉ trang hiện tại',
    'Credentials': 'Tên đăng nhập và mật khẩu', 'None': 'Không cần',
    'Uses an LLM when credentials are configured; otherwise, returns Markdown without an API key.': 'Dùng AI nếu đã kết nối; nếu chưa, lưu nội dung dưới dạng Markdown.',
    'Extracts structured JSON using CSS selectors. No API key required.': 'Lấy dữ liệu bằng bộ chọn CSS, không cần kết nối AI.',
    'Collects browser content as clean Markdown. No API key required.': 'Lưu nội dung trang dưới dạng Markdown, không cần kết nối AI.',
    'Loading AI connection...': 'Đang tải kết nối AI...', 'Refresh models': 'Tải lại model',
    'Select a file or folder': 'Chọn tệp hoặc thư mục', 'Up one level': 'Lên thư mục cha', 'Select this folder': 'Chọn thư mục này',
    'Add a project folder on this host': 'Thêm thư mục dự án trên máy này', 'Allow and select project': 'Cho phép và chọn dự án',
    'Allow this local workbench to read this folder and prepare repair drafts. Applying edits requires a separate review and confirmation.': 'Cho phép ứng dụng đọc thư mục và chuẩn bị bản sửa thử nghiệm. Bạn sẽ duyệt riêng trước khi áp dụng thay đổi.',
    'Create a custom data processing skill': 'Tạo công cụ phân tích riêng', 'Skill ID (slug)': 'Mã công cụ (không dấu)',
    'Display name': 'Tên hiển thị', 'Task description': 'Mô tả công việc', 'System instructions / prompt': 'Hướng dẫn cho AI',
    'Cancel': 'Hủy', 'Close dialog': 'Đóng cửa sổ', 'Save and select skill': 'Lưu và chọn công cụ',
    'Sign in to continue scraping': 'Đăng nhập để tiếp tục thu thập', 'Open sign-in browser': 'Mở trình duyệt đăng nhập',
    'Continue after sign-in': 'Tiếp tục sau khi đăng nhập', 'Retry saved profile': 'Thử lại với phiên đã lưu',
    'Use saved profile': 'Dùng phiên đã lưu', 'Stop job': 'Dừng tác vụ', 'Submit credentials': 'Gửi thông tin đăng nhập',
    'Username / Email': 'Tên đăng nhập / Email', 'Password': 'Mật khẩu', 'TOTP secret (if configured)': 'Mã bí mật TOTP (nếu có)',
    'Complete sign-in and any required two-factor authentication in the browser window, then select "Continue after sign-in".': 'Hoàn tất đăng nhập và xác thực hai bước trong trình duyệt, rồi chọn "Tiếp tục sau khi đăng nhập".',
    'Switch Google account (new session)': 'Đổi tài khoản Google (phiên mới)',
    'Remember these origins for this profile and source': 'Ghi nhớ địa chỉ đã cho phép cho phiên và nguồn này',
    'Allow this origin and continue': 'Cho phép địa chỉ này và tiếp tục',
    'Allow this origin for this job and retry': 'Cho phép địa chỉ này cho tác vụ và thử lại',
    'URL pattern / next button selector': 'Mẫu URL / bộ chọn nút sang trang',
    'Prepare an isolated repair draft': 'Chuẩn bị bản sửa thử nghiệm riêng', 'Maximum bug groups per draft': 'Số nhóm lỗi tối đa trong mỗi bản sửa',
    'Test commands (one per line, optional)': 'Lệnh kiểm thử (mỗi dòng một lệnh, không bắt buộc)',
    'Leave blank to detect Flutter, pytest, or npm tests. Tests must pass before Apply is available.': 'Để trống để tự nhận diện Flutter, pytest hoặc npm. Kiểm thử phải đạt trước khi áp dụng bản sửa.',
    'Executive Report & KPI Digest': 'Báo cáo tổng hợp và chỉ số chính',
    'Trend & Pattern Deep-Dive': 'Phân tích xu hướng và quy luật',
    'Descriptive Scenario Bounds': 'Khoảng phân bố dữ liệu',
    'Chart Power (Interactive BI Charts)': 'Biểu đồ tương tác',
    'Data Bug Doctor & Anomaly Repair': 'Kiểm tra và làm sạch dữ liệu',
    'Data-Driven UI/UX & Prototype Designer': 'Thiết kế giao diện từ dữ liệu',
    'Project Improver & Gap Backlog': 'Đối chiếu và cải thiện dự án',
    'Interactive Slide Deck Builder': 'Tạo bản trình chiếu tương tác',
    'Competitor Battlecard & SWOT Matrix': 'So sánh đối thủ và phân tích SWOT',
    'SEO & Content Strategy Matrix': 'Phân tích SEO và nội dung',
    'Knowledge Graph & RAG Q&A Dataset': 'Sơ đồ kiến thức và bộ hỏi đáp',
    'Monitoring & Alert Rules Generator': 'Tạo quy tắc theo dõi và cảnh báo',
    'Isolated Bug Repair & Reviewed Apply': 'Tạo và duyệt bản sửa lỗi',
    'Create an executive summary with key performance indicators, source distribution, and strategic recommendations.': 'Tổng hợp các chỉ số quan trọng, nguồn dữ liệu và đề xuất hành động.',
    'Analyze key trends, topic clusters, price and score distributions, and recurring market signals.': 'Phân tích xu hướng chính, nhóm chủ đề, phân bố giá và các tín hiệu lặp lại.',
    'Summarize observed P25 / median / P75 for an explicitly selected numeric metric; no predictive probabilities.': 'Tính P25, trung vị và P75 của trường số đã chọn. Không đưa ra xác suất dự đoán.',
    'Create interactive analytical charts and export a Chart.js dashboard as charts_dashboard.html.': 'Tạo biểu đồ tương tác và xuất tệp báo cáo HTML để xem hoặc chia sẻ.',
    'Validate dataset quality and export reviewed records. Crash telemetry checks missing evidence and inconsistent counts without imputing observations or treating high impact as a data error.': 'Kiểm tra chất lượng và xuất dữ liệu đã rà soát. Với dữ liệu lỗi ứng dụng, chỉ ra bằng chứng thiếu và số liệu không nhất quán, không tự tạo thêm quan sát.',
    'Design a UI around the dataset, with design tokens, filters, cards, and tables, and export a working ui_prototype.html.': 'Tạo giao diện mẫu từ dữ liệu, gồm bộ lọc, thẻ và bảng, rồi xuất tệp HTML chạy được.',
    'Compare collected evidence with a reference project or industry benchmarks to produce a gap analysis and a prioritized P0/P1/P2 improvement backlog.': 'Đối chiếu dữ liệu với dự án tham chiếu, chỉ ra điểm còn thiếu và lập danh sách cải thiện theo mức ưu tiên.',
    'Build an executive presentation and export an interactive slide_deck.html with keyboard navigation.': 'Tổng hợp kết quả thành bản trình chiếu HTML tương tác, hỗ trợ chuyển trang bằng bàn phím.',
    'Assess strengths, weaknesses, opportunities, and threats, along with pricing position and competitive advantages.': 'Phân tích điểm mạnh, điểm yếu, cơ hội, rủi ro, vị thế giá và lợi thế cạnh tranh.',
    'Identify keyword clusters, content gaps, and topic groups, then recommend editorial priorities.': 'Nhận diện nhóm từ khóa, nội dung còn thiếu và chủ đề cần ưu tiên.',
    'Create a Mermaid entity graph and a question-and-answer dataset for RAG or FAQs, with _meta.source_url citations.': 'Tạo sơ đồ liên kết kiến thức và bộ câu hỏi đáp, kèm đường dẫn nguồn để đối chiếu.',
    'Prepare monitoring specifications with metric direction, baseline requirements, and activation conditions. Rules remain disabled until the required evidence and thresholds are supplied.': 'Chuẩn bị quy tắc theo dõi, số liệu tham chiếu và điều kiện kích hoạt. Chỉ bật khi có đủ bằng chứng và ngưỡng cần thiết.',
    'Triage bug groups, investigate and repair code in an isolated repository snapshot, run tests, and prepare a reviewed patch. Apply to the source project only after explicit confirmation.': 'Phân loại lỗi, điều tra và sửa trên bản sao dự án, chạy kiểm thử và chuẩn bị bản vá. Chỉ áp dụng vào dự án gốc khi bạn xác nhận.',
    'reporting': 'Báo cáo', 'analytics': 'Phân tích', 'forecasting': 'Phân bố', 'visualization': 'Biểu đồ',
    'data_quality': 'Dữ liệu', 'design_ui': 'Giao diện', 'engineering': 'Kỹ thuật', 'presentation': 'Trình chiếu', 'strategy': 'Chiến lược', 'custom': 'Tùy chỉnh',
    'Gemini uses the official Antigravity CLI with private workbench settings. Antigravity manages Google sign-in in its secure account store. Direct Claude account sign-in for third-party products requires approval from Anthropic.': 'Gemini sử dụng Antigravity CLI chính thức và cấu hình riêng cho ứng dụng. Antigravity quản lý đăng nhập Google. Kết nối trực tiếp tài khoản Claude trong sản phẩm bên thứ ba cần được Anthropic chấp thuận.',
    'URL pattern / next button selector': 'Mẫu URL / bộ chọn nút sang trang',
    'Complete collection settings': 'Cấu hình thu thập chi tiết',
    'We will collect this data before running your analysis.': 'Dữ liệu sẽ được thu thập trước khi chạy phân tích.',
    'Enter valid JSON for the CSS selector configuration.': 'Nhập cấu hình bộ chọn CSS đúng định dạng JSON.',
    'Clear your cache, saved sign-in profiles, and remembered origin approvals? Your active jobs will stop before cleanup. Exported reports and configuration will be retained.': 'Xóa bộ nhớ đệm, phiên đăng nhập đã lưu và các địa chỉ đã cho phép? Tác vụ đang chạy sẽ được dừng trước khi xóa. Báo cáo đã xuất và cấu hình vẫn được giữ lại.',
    'Clear the embedded scraper cache, saved profiles, and remembered origin approvals from storage shared with the CLI and SDK? Active workbench jobs will stop before cleanup. Exported reports, uploads, and configuration will be retained.': 'Xóa bộ nhớ đệm thu thập, phiên đăng nhập và các địa chỉ đã cho phép, dùng chung với CLI và SDK? Tác vụ đang chạy sẽ được dừng trước khi xóa. Báo cáo, tệp đã tải lên và cấu hình vẫn được giữ lại.',
    'Clearing...': 'Đang xóa...',
    'Stopping active jobs and clearing cached data and profiles...': 'Đang dừng tác vụ và xóa bộ nhớ đệm, phiên đăng nhập...',
    'Unable to clear cached data and profiles. Please try again.': 'Chưa thể xóa bộ nhớ đệm và phiên đăng nhập. Hãy thử lại.',
    'Unable to connect. Please try again.': 'Chưa thể kết nối. Hãy thử lại.',
    'Unable to stop task. Please retry.': 'Chưa thể dừng tác vụ. Hãy thử lại.',
    'CSS selector configuration (JSON)': 'Cấu hình bộ chọn CSS (JSON)',
    'Use {page} where the page number should appear.': 'Đặt {page} vào vị trí số trang trong link.',
    'Enter the CSS selector for the next-page button.': 'Nhập bộ chọn CSS của nút chuyển sang trang tiếp theo.',
  };
  const excluded = 'script,style,pre,code,textarea,[data-user-content],#statusText,#keyText,#logs,#logConsole,#dataPreview,#tableContainer,#pagesContainer,#skillDetailView,#skillSubTabs,#chartsContainer,#statsTableBody,#trendsList,#gapsList,#actionsList,#execSummaryText,#itemsTableWrap,#rawJsonPre,#scrapeTasksContainer,#scrapeJobsList,#uploadedFilesList,#fsEntriesList,#authReason,#scrapeAuthReason,#aiConnectionModel,#llmModel,#llmModelSelect';
  const reverse = Object.fromEntries(Object.entries(vi).map(([english, translated]) => [translated, english]));
  function savedLanguage() {
    const cookie = document.cookie.split('; ').find(value => value.startsWith('agent-workbench-language='));
    if (cookie) return cookie.split('=')[1] === 'vi' ? 'vi' : 'en';
    try { return localStorage.getItem('agent-workbench-language') === 'vi' ? 'vi' : 'en'; } catch (_) { return 'en'; }
  }
  let language = savedLanguage();
  const originals = new WeakMap();
  const attributes = new WeakMap();
  function t(text) {
    if (language === 'en') return reverse[text] || text;
    if (vi[text]) return vi[text];
    const patterns = [
      [/^(\d+) analysis tools selected\.$/, '$1 công cụ phân tích đã được chọn.'],
      [/^(\d+) skills$/, '$1 công cụ'], [/^Recent tasks \((\d+)\)$/, 'Lịch sử ($1)'],
      [/^(\d+) events$/, '$1 sự kiện'], [/^(\d+) file\(s\) • (\d+) scrape task\(s\)$/, '$1 tệp • $2 tác vụ thu thập'],
      [/^(\d+) duplicates removed$/, 'Đã loại $1 bản ghi trùng'],
      [/^Connected to (Codex|Gemini)(.*)\.$/, 'Đã kết nối $1$2.'],
      [/^Sign in with (ChatGPT|Google) to connect (Codex|Gemini)\.$/, 'Đăng nhập bằng $1 để kết nối $2.'],
      [/^Waiting for (ChatGPT|Google) sign-in\.\.\.$/, 'Đang chờ đăng nhập bằng $1...'],
      [/^(Codex|Gemini) is now the primary AI for Scraper and Analyst\.$/, 'Đã chọn $1 làm AI cho thu thập và phân tích.'],
      [/^Primary AI: (.+)$/, 'AI đang dùng: $1'],
      [/^Extraction (\d+):$/, 'Thu thập $1:'],
      [/^Open (.+) ↗$/, 'Mở $1 ↗'],
      [/^Cache cleared\. Removed (\d+) profiles? and stopped (\d+) active jobs?\.$/, 'Đã xóa bộ nhớ đệm, $1 phiên đăng nhập và dừng $2 tác vụ.'],
      [/^Apply this reviewed patch to ([\s\S]+)\?\nRevision: ([a-f0-9]{64})\nThe files will become uncommitted changes\. Existing work is checked for conflicts first\.$/, 'Áp dụng bản sửa đã duyệt vào $1?\nPhiên bản: $2\nCác thay đổi sẽ được lưu nhưng chưa commit. Ứng dụng sẽ kiểm tra xung đột với công việc hiện có trước khi áp dụng.'],
    ];
    for (const [pattern, replacement] of patterns) if (pattern.test(text)) return text.replace(pattern, replacement);
    return text;
  }
  function translateNode(node) {
    if (node.nodeType !== Node.TEXT_NODE || !node.parentElement
        || (node.parentElement.closest(excluded) && !node.parentElement.closest('[data-ui-copy]'))) return;
    const old = originals.get(node);
    const source = old && node.nodeValue === old.last ? old.source : node.nodeValue;
    const clean = source.trim().replace(/\s+/g, ' ');
    if (!clean) return;
    const translated = t(clean);
    const value = translated === clean ? source : source.replace(source.trim(), translated);
    originals.set(node, {source, last: value});
    if (node.nodeValue !== value) node.nodeValue = value;
  }
  function translateTree(root) {
    if (root.nodeType === Node.TEXT_NODE) { translateNode(root); return; }
    if (!(root instanceof Element) && root !== document.body) return;
    if (root.closest?.(excluded) && root.tagName !== 'TEXTAREA'
        && !root.closest('[data-ui-copy]') && !root.querySelector('[data-ui-copy]')) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) translateNode(walker.currentNode);
    for (const element of [root, ...root.querySelectorAll('[placeholder],[title],[aria-label]')]) {
      if (element.closest?.(excluded) && element.tagName !== 'TEXTAREA' && !element.closest('[data-ui-copy]')) continue;
      let values = attributes.get(element); if (!values) { values = {}; attributes.set(element, values); }
      for (const key of ['placeholder', 'title', 'aria-label']) {
        if (!element.hasAttribute(key)) continue;
        const current = element.getAttribute(key);
        const old = values[key]; const source = old && current === old.last ? old.source : current;
        const last = t(source); values[key] = {source, last};
        if (current !== last) element.setAttribute(key, last);
      }
    }
  }
  function refresh() { translateTree(document.body); document.documentElement.lang = language; }
  window.WorkbenchLocale = {
    t, refresh, get language() { return language; },
    set(value) {
      language = value === 'vi' ? 'vi' : 'en';
      try { localStorage.setItem('agent-workbench-language', language); } catch (_) {}
      document.cookie = `agent-workbench-language=${language}; Path=/; Max-Age=31536000; SameSite=Strict`;
      refresh(); window.dispatchEvent(new CustomEvent('workbench-language-changed'));
    }
  };
  const observer = new MutationObserver(records => {
    const roots = new Set();
    for (const record of records) {
      if (record.type === 'characterData') translateNode(record.target);
      else if (record.type === 'attributes') roots.add(record.target);
      else record.addedNodes.forEach(node => { if (node.nodeType === Node.TEXT_NODE) translateNode(node); else if (node instanceof Element) roots.add(node); });
    }
    roots.forEach(translateTree);
  });
  observer.observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['placeholder', 'title', 'aria-label']});
  window.addEventListener('storage', event => { if (event.key === 'agent-workbench-language') { language = event.newValue === 'vi' ? 'vi' : 'en'; refresh(); window.dispatchEvent(new CustomEvent('workbench-language-changed')); } });
  const syncLanguage = () => { const saved = savedLanguage(); if (saved !== language) { language = saved; refresh(); window.dispatchEvent(new CustomEvent('workbench-language-changed')); } };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) syncLanguage(); });
  window.addEventListener('pageshow', syncLanguage);
  refresh();
})();
