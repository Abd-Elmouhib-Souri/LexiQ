"""Refus motivés pour les calculs comptables non servis par Track B.

Les questions de recherche juridique et de lecture documentaire restent distinctes.
Aucun taux, formule ou montant n'est produit par cette couche.
"""

import re
import unicodedata


def normalize(text: str) -> str:
    text = ''.join(c for c in unicodedata.normalize('NFKD', text.casefold())
                   if not unicodedata.combining(c))
    return text.translate(str.maketrans('أإآى', 'اااي'))


# Familles de capacités, sans identifiant ni réponse du jeu de référence.
_RULES = (
    (r'net a payer|salaire net|fiche de paie complete|الاجر الصافي|الاجر الصافى',
     'Le calcul du net et du bulletin complet peut dépendre de plusieurs retenues et paramètres individuels. Les référentiels nécessaires, notamment CNSS et IRPP, ne sont pas intégrés et vérifiés dans Track B.',
     'قد يعتمد حساب الاجر الصافي وكشف الاجر الكامل على عدة اقتطاعات ومعطيات فردية. المراجع اللازمة ومنها الضمان الاجتماعي والضريبة غير مدمجة ومتحقق منها في المسار B.'),
    (r'cnss|cotisation|ضمان الاجتماعي|الضمان الاجتماعي',
     'Track B ne calcule pas les cotisations CNSS et ne fournit pas de taux de mémoire : les référentiels nécessaires ne sont pas intégrés et vérifiés dans le moteur.',
     'لا يحسب المسار B مساهمات الضمان الاجتماعي ولا يقدم نسبا من الذاكرة لان المراجع اللازمة غير مدمجة ومتحقق منها في المحرك.'),
    (r'irpp|impot sur le revenu|الضريبة علي الدخل|الضريبه علي الدخل',
     'Les référentiels IRPP et les règles de déductions nécessaires au calcul ne sont pas intégrés et vérifiés dans Track B.',
     'مراجع الضريبة على الدخل وقواعد الخصم اللازمة للحساب غير مدمجة ومتحقق منها في المسار B.'),
    (r'factures?|فواتير|فاتورة',
     'Track B ne contrôle pas les factures, leur TVA, les doublons ou les impayés et ne dispose pas du grand livre.',
     'لا يراقب المسار B الفواتير او الضريبة عليها او التكرار وعدم الخلاص ولا تتوفر لديه بيانات دفتر الحسابات.'),
    (r'depenses?|note de frais|deductible|مصاريف|صرفنا|المحروقات',
     'Track B ne classe ni ne compare les dépenses et ne dispose pas des données comptables ou règles fiscales de déductibilité nécessaires.',
     'لا يصنف المسار B النفقات او يقارنها ولا تتوفر المعطيات المحاسبية وقواعد الخصم الجبائي اللازمة.'),
    (r'\bratios?\b|liquidite|chiffre d.affaires|مديونية|المديونيه',
     'Les ratios financiers ne sont pas servis : les états financiers, le chiffre d’affaires et les données comptables nécessaires ne sont pas fournis.',
     'لا يحسب المسار B النسب المالية لعدم توفر القوائم المالية والمعطيات المحاسبية اللازمة.'),
    (r'heures? (?:supplementaires?|de nuit)|majoration|ساعات اضافية|الساعات الاضافية',
     'Des règles légales ou conventionnelles encadrent les heures supplémentaires et majorations, mais leur application dépasse le périmètre actuel du moteur Track B.',
     'توجد قواعد قانونية او اتفاقية للساعات الاضافية وزياداتها لكن تطبيقها يتجاوز النطاق الحالي لمحرك المسار B.'),
    (r'conge|maternite|الرخصة السنوية|ايام الرخصة',
     'Des règles légales ou conventionnelles existent pour les congés ; leur décompte et leur indemnisation dépassent le périmètre actuel du moteur Track B.',
     'توجد قواعد قانونية او اتفاقية للرخص لكن حساب ايامها والتعويض عنها يتجاوز النطاق الحالي لمحرك المسار B.'),
    (r'indemnite.*licenciement|fin de service|غرامة الطرد|مكافاة نهاية الخدمة',
     'Des règles légales ou conventionnelles existent pour les indemnités de rupture. Leur application dépasse le périmètre actuel de Track B : une formule ne constitue pas un montant fixe de prime vérifié.',
     'توجد قواعد قانونية او اتفاقية لتعويضات نهاية الخدمة او الطرد لكن تطبيقها يتجاوز نطاق المسار B الحالي والصيغة ليست مبلغ منحة ثابتا متحققا منه.'),
    (r'simul|augmentation|زادت الاجور|زيادة افتراضية',
     'Les simulations de hausse sont hors périmètre : Track B restitue les montants des grilles vérifiées, sans inventer de grille future.',
     'محاكاة الزيادات خارج النطاق فالمسار B يقدم مبالغ الجداول المتحقق منها دون اختراع جدول مستقبلي.'),
    (r'convert|equival(?:ent|ence|oir|aut).*(?:mensuel|horaire)|(?=.*(?:taux horaire|a l[\u0027\u2019]heure))(?=.*(?:mensuel|par mois))|تحويل|(?:كم|ما).*(?:يساوي|يعادل).*(?:الشهر|شهري)',
     'La conversion horaire/mensuelle n’est pas servie : aucune méthode applicable à cette conversion n’est intégrée et vérifiée dans le moteur. Track B conserve l’unité imprimée dans la grille.',
     'لا يقدم المحرك التحويل بين الاجر بالساعة والاجر الشهري لعدم ادماج طريقة منطبقة ومتحقق منها لهذا التحويل ويحافظ المسار B على وحدة الجدول المطبوعة.'),
    (r'convention.cadre|الاتفاقية المشتركة الاطارية',
     'Track B ne sert pas de grille salariale sectorielle ni de montant fixe de prime pour une requête fondée sur une convention-cadre. Précisez une convention sectorielle vérifiée.',
     'لا يقدم المسار B جدول اجور قطاعيا او مبلغ منحة ثابتا لطلب يستند الى اتفاقية اطارية. يلزم تحديد اتفاقية قطاعية متحقق منها.'),
    (r'\bsmag\b',
     'Le salaire minimum agricole (SMAG) existe, mais le référentiel agricole est exclu fonctionnellement de l’opération SMIG actuelle de Track B, réservée au minimum non agricole.',
     'يوجد اجر ادنى فلاحي SMAG لكن مرجعه مستبعد وظيفيا من عملية SMIG الحالية في المسار B المخصصة للحد الادنى غير الفلاحي.'),
    (r'fonction publique|الوظيفة العمومية|services informatiques',
     'Aucune grille de salaire vérifiée pour ce secteur n’est disponible dans le périmètre actuel de Track B.',
     'لا يتوفر جدول اجور متحقق منه لهذا القطاع في النطاق الحالي للمسار B.'),
    (r'(?=.*(?:cadres superieurs|اطار عال))(?=.*(?:travaux publics|\bbtp\b|البناء والاشغال العمومية))|(?=.*(?:ouvrier\w* agricole|عامل فلاحي|العامل الفلاحي))(?=.*(?:construction metallique|البناء المعدني))',
     'La population demandée n’est pas couverte par la grille sectorielle indiquée ; aucun montant ne peut être calculé pour cette combinaison.',
     'الفئة المطلوبة غير مغطاة في الجدول القطاعي المذكور ولا يمكن حساب مبلغ لهذه التركيبة.'),
)


def is_payslip_reading(message: str) -> bool:
    """Lecture d'une fiche explicitement demandée, sans absorber droit ou calcul."""
    text=normalize(message)
    piece=re.search(r'\b(?:fiche|bulletin)\s+de\s+(?:paie|salaire)\b|كشف\s+(?:الاجر|الراتب)|قسيمة\s+(?:الاجر|الراتب)',text)
    if not piece:
        return False
    if re.search(r'\b(?:calcul\w*|simul\w*|estim\w*|redig\w*|gener\w*|cree\w*|loi|code|article|droits?|obligations?|convention|juridique|reglementation)\b|احسب|حساب|اكتب|حرر|انشئ|قانون|مجلة|حقوق|واجبات|اتفاقية',text):
        return False
    reading=re.search(r'\b(?:analys\w*|extrai\w*|lis|lire|relis|lecture|affich\w*|verifi\w*)\b|حلل|اقرا|استخرج|اعرض',text)
    printed=re.search(r'\b(?:sur|dans|imprim\w*|indiqu\w*|mentionn\w*|figure\w*)\b|المطبوع|المذكور|في هذا|في هذه|في\s+(?:كشف|قسيمة)',text)
    return bool(reading or printed)


def payroll_scope_refusal(message: str) -> dict[str, str] | None:
    text = normalize(message)
    if is_payslip_reading(message):
        return None
    # Ne pas interdire une recherche de droit ou la lecture d'un document au
    # seul motif qu'il mentionne un domaine hors calcul Track B.
    if re.search(r'\b(?:article|loi|juridique|texte legal)\b|نص قانون|الفصل', text):
        return None
    if re.search(r'\b(?:droits?|obligations?|prevoit|stipule|dispose|doit)\b|que dit.*convention|code du travail|حقوق|واجبات|مجلة الشغل', text):
        return None
    # Une question portant sur une pièce précise relève de sa lecture, pas
    # d'une capacité comptable supposée d'après le seul mot « net » ou « TVA ».
    if re.search(r'\b(?:ce|cet|cette|mon|notre)\s+(?:\w+\s+){0,3}(?:facture|bulletin|document|pdf|scan)\b|(?:هذه|هذا)\s+(?:الفاتورة|الوثيقة|الكشف)', text):
        return None
    if re.search(r'(?:analyse|lis|extrais|حلل|اقرا|استخرج).*(?:document|facture|pdf|scan|وثيقة|فاتورة)', text):
        return None
    for pattern, fr, ar in _RULES:
        if re.search(pattern, text):
            return {'code': 'HORS_SCOPE', 'message_fr': fr, 'message_ar': ar}
    return None
